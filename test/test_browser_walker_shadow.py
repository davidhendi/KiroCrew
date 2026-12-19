"""The snapshot walker in a real headless Chromium, on a web-component dialog.

Alaska Airlines draws its fare upsell as ``<fs-auro-dialog>``: a 0-px-high host
whose open shadow root holds a fixed dialog with a ``<slot>``, and the dialog's
content (a scroll box) is the host's light-DOM child. Its buttons are
``<auro-button>``s: an inner shadow ``<button>`` around a ``<slot>``, labelled by
the host's text. ``offsetParent`` is null across the shadow boundary and a shadow
button's own ``textContent`` holds no slotted text, so the walker judges
visibility with ``checkVisibility()`` and names through ``assignedNodes()``.

The browser is pinned, never searched for: set ``KIROCREW_TEST_CHROMIUM`` to a
Chromium binary to run this test, which skips without it. The same page shape
runs on every CI host in ``website/src/test/snapshotWalker.shadowDom.test.ts``.
"""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
from pathlib import Path
from typing import Any

import pytest
from spawn_test_helpers import unblocked_signals

from kiro_crew.browser_harness import html_redaction, ops
from kiro_crew.browser_harness.relay import CdpRelay
from kiro_crew.security import redact_credentials, redaction_switch
from kiro_crew.testing.synthetic_credentials import synth

CHROMIUM_ENV = "KIROCREW_TEST_CHROMIUM"
#: The html-read checks run only on the Chromium binary pinned in the variable.
needs_chromium = pytest.mark.skipif(
    not os.environ.get(CHROMIUM_ENV), reason=f"needs a Chromium binary pinned in {CHROMIUM_ENV}"
)


@pytest.fixture
def redaction_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner's redaction switch reads ON (its shipped default is OFF)."""
    monkeypatch.setattr(redaction_switch, "_path", lambda: tmp_path / "redaction.json")
    monkeypatch.setattr(redaction_switch, "DEFAULT_REDACTION_ENABLED", True)


PAGE = """<!doctype html><html><body style="margin:0">
<script>
class XButton extends HTMLElement {
  constructor() { super(); this.attachShadow({mode: 'open'}).innerHTML =
    '<button style="padding:8px"><span style="overflow:hidden"><slot></slot></span></button>'; }
}
class XDialog extends HTMLElement {
  constructor() { super(); this.attachShadow({mode: 'open'}).innerHTML =
    '<div style="position:fixed;top:40px;left:40px;width:400px;height:200px;background:#fff"><slot></slot></div>'; }
}
class XLabel extends HTMLElement {
  constructor() { super(); this.attachShadow({mode: 'open'}).innerHTML =
    '<button style="padding:8px"><slot name="label"></slot><slot style="display:none"></slot></button>'; }
}
customElements.define('x-button', XButton);
customElements.define('x-dialog', XDialog);
customElements.define('x-label', XLabel);
</script>
<main><p>Fares</p><x-button id="cart">Add to cart</x-button>
<x-button id="pay">Pay<textarea style="display:none">tok-in-markup</textarea><span hidden>note-hidden</span></x-button>
<x-button>Continue <span style="display:contents">to seats</span></x-button>
<x-button>$1<span>.99</span></x-button>
<x-label><span slot="label">Book</span>stray-text</x-label></main>
<x-dialog style="display:block;height:0"><div style="position:relative;overflow:auto;height:180px">
  <h2>Get your money back</h2><x-button>Continue with flights</x-button></div></x-dialog>
<div style="display:none"><button>Hidden away</button></div>
</body></html>"""

_INPUT_TYPES = (
    "button",
    "checkbox",
    "color",
    "date",
    "datetime-local",
    "email",
    "file",
    "hidden",
    "image",
    "month",
    "number",
    "password",
    "radio",
    "range",
    "reset",
    "search",
    "submit",
    "tel",
    "text",
    "time",
    "url",
    "week",
)


def _value_carriers(name: str) -> str:
    inputs = "".join(
        (
            f'<input type="{input_type}" name="{name}" value="' f'{input_type.upper()}-LABEL">'
            if input_type in {"button", "reset", "submit"}
            else f'<input type="{input_type}" name="{name}" ' 'value="CONTROL-STATE-SENTINEL">'
        )
        for input_type in _INPUT_TYPES
    )
    option_label = (
        f"SECRET-{name.upper()}-OPTION-LABEL"
        if name.startswith("apiToken")
        else "plain option label"
    )
    return (
        inputs
        + f'<textarea name="{name}">CONTROL-STATE-SENTINEL</textarea>'
        + f'<select name="{name}"><optgroup value="CONTROL-STATE-SENTINEL">'
        + f'<option value="CONTROL-STATE-SENTINEL">{option_label}</option></optgroup></select>'
        + '<datalist><option value="CONTROL-STATE-SENTINEL">choice</option></datalist>'
        + '<button value="CONTROL-STATE-SENTINEL">button label</button>'
        + '<output value="CONTROL-STATE-SENTINEL">output label</output>'
        + '<meter value="CONTROL-STATE-SENTINEL">meter label</meter>'
        + '<progress value="CONTROL-STATE-SENTINEL">progress label</progress>'
        + '<ol><li value="CONTROL-STATE-SENTINEL">item</li></ol>'
        + '<data value="CONTROL-STATE-SENTINEL">data label</data>'
        + f'<object><param name="{name}" value="CONTROL-STATE-SENTINEL"></object>'
        + "".join(
            f'<div role="{role}" name="{name}" value="CONTROL-STATE-SENTINEL" '
            'aria-valuenow="CONTROL-STATE-SENTINEL" '
            'aria-valuetext="CONTROL-STATE-SENTINEL">role label</div>'
            for role in ("slider", "spinbutton", "combobox", "textbox")
        )
    )


HTML_READ_PAGE = (
    "<!doctype html><html><body><p>kept prose</p>"
    + _value_carriers("quantity")
    + _value_carriers("apiToken")
    + "<template>"
    + _value_carriers("quantity")
    + _value_carriers("apiTokenTemplate")
    + "</template>"
    + "".join(
        f'<{tag}><input value="RAW-TEXT-SENTINEL"></{tag}>'
        for tag in (
            "script",
            "style",
            "xmp",
            "iframe",
            "noembed",
            "noframes",
            "noscript",
            "textarea",
        )
    )
    + '<plaintext><input value="RAW-TEXT-SENTINEL"></plaintext></body></html>'
)

_LISTENING = re.compile(rb"DevTools listening on (ws://\S+)")


async def _evaluate(
    binary: str,
    profile: Path,
    page: str,
    expression: str,
) -> Any:
    with unblocked_signals():
        proc = await asyncio.create_subprocess_exec(
            binary,
            "--headless=new",
            "--no-first-run",
            "--disable-gpu",
            "--no-sandbox",
            "--remote-debugging-port=0",
            f"--user-data-dir={profile}",
            "about:blank",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            # The browser's per-user state outside --user-data-dir (NSS db, caches)
            # goes under HOME and XDG dirs: point them, and the CWD, into the test's
            # own directory so nothing outlives the run. Chromium's singleton socket
            # lives in TMPDIR and aborts on a path past the unix-socket limit, which
            # the runner's per-test temp base can exceed.
            cwd=str(profile.parent),
            env={
                **os.environ,
                "HOME": str(profile.parent / "home"),
                "XDG_CACHE_HOME": str(profile.parent / "cache"),
                "XDG_CONFIG_HOME": str(profile.parent / "config"),
                "TMPDIR": os.environ.get("KIROCREW_TEST_SHORT_TMP_ROOT") or tempfile.gettempdir(),
            },
        )
    relay = CdpRelay()
    drain: asyncio.Task[bytes] | None = None
    try:
        assert proc.stderr is not None
        url = None
        while url is None:
            line = await asyncio.wait_for(proc.stderr.readline(), 30)
            if not line:
                raise RuntimeError("chromium exited before it listened")
            found = _LISTENING.search(line)
            url = found.group(1).decode() if found else None
        # Keep reading so a chatty Chromium never blocks on a full pipe.
        drain = asyncio.ensure_future(proc.stderr.read())
        await relay.start(url)
        target = (await relay.send("Target.createTarget", {"url": "about:blank"}))["targetId"]

        async def ignore(_msg: dict[str, Any]) -> None:
            return None

        sid = await relay.attach(target, ignore)
        tree = await relay.send("Page.getFrameTree", {}, sid)
        frame = tree["frameTree"]["frame"]["id"]
        # Parses and runs the page's scripts before it answers, so the custom
        # elements are defined and upgraded by the time the walker runs.
        await relay.send("Page.setDocumentContent", {"frameId": frame, "html": page}, sid)
        out = await relay.send(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True},
            sid,
        )
        return out["result"]["value"]
    finally:
        await relay.close()
        if proc.returncode is None:
            proc.terminate()
        await asyncio.wait_for(proc.wait(), 30)
        if drain is not None:
            await drain


async def _snapshot(binary: str, profile: Path) -> list[dict[str, Any]]:
    value = await _evaluate(binary, profile, PAGE, f"{ops.WALKER_SOURCE}.snapshot()")
    return value["nodes"]


def test_a_slotted_web_component_dialog_and_its_buttons_are_in_the_snapshot(
    tmp_path: Path,
) -> None:
    binary = os.environ.get(CHROMIUM_ENV, "")
    if not binary:
        pytest.skip(f"{CHROMIUM_ENV} is not set")
    nodes = asyncio.run(_snapshot(binary, tmp_path / "profile"))
    buttons = [n["name"] for n in nodes if n["role"] == "button"]
    # A shadow <button> is named by the text slotted into it.
    assert "Add to cart" in buttons
    # Slotted field text and hidden slotted text never join a name.
    assert "Pay" in buttons
    assert not any("tok-in-markup" in b or "note-hidden" in b for b in buttons)
    # A display:contents wrapper's text counts; pieces join as drawn; a hidden
    # slot adds nothing.
    assert "Continue to seats" in buttons
    assert "$1.99" in buttons
    assert "Book" in buttons
    # The dialog slotted into a fixed shadow box is walked, buttons and heading.
    assert "Continue with flights" in buttons
    assert any(n["role"] == "heading" and n["name"] == "Get your money back" for n in nodes)
    # display: none still hides.
    assert "Hidden away" not in buttons
    assert all(n.get("ref") for n in nodes if n["role"] == "button")


@needs_chromium
def test_html_read_blanks_control_state_and_raw_text_bodies(tmp_path: Path) -> None:
    binary = os.environ[CHROMIUM_ENV]
    out = asyncio.run(
        _evaluate(
            binary,
            tmp_path / "html-profile",
            HTML_READ_PAGE,
            f"{ops.WALKER_HTML_SOURCE}.read(null, 'html')",
        )
    )
    assert out["ok"] is True
    html = out["content"]
    assert "CONTROL-STATE-SENTINEL" not in html
    assert "RAW-TEXT-SENTINEL" not in html
    assert "SECRET-APITOKEN-OPTION-LABEL" not in html
    # No secret-name check runs inside template content, inert markup no one
    # types into: its option text comes back as page text does.
    assert "SECRET-APITOKENTEMPLATE-OPTION-LABEL" in html
    # An html read keeps no `value`, a button input's label included.
    for label in ("SUBMIT-LABEL", "RESET-LABEL", "BUTTON-LABEL"):
        assert label not in html
    assert "kept prose" in html
    assert ">button label</button>" in html


@needs_chromium
def test_html_read_drops_an_attribute_name_set_attribute_refuses(tmp_path: Path) -> None:
    binary = os.environ[CHROMIUM_ENV]
    page = (
        '<!doctype html><html><head><base href="https://site.example/app/"></head>'
        '<body><div @keydown="ATTR-NAME-SECRET" '
        '@click.prevent="/go?token=ATTR-URL-SECRET&amp;v=2">kept text</div>'
        '<a href="https:\\\\alice:BS-1@files.example/report">a</a>'
        '<a href="http://[::1?token=BAD-1">b</a>'
        '<img data-src="//user:DSRC-1@cdn.example/a.png">'
        '<div data-z="https://u:SP-4 PART@h.example/">z</div>'
        '<div title="note: plain" data-next="/relative/page">k</div></body></html>'
    )
    out = asyncio.run(
        _evaluate(
            binary, tmp_path / "attr-profile", page, f"{ops.WALKER_HTML_SOURCE}.read(null, 'html')"
        )
    )
    assert out["ok"] is True
    html = out["content"]
    assert "ATTR-NAME-SECRET" not in html
    assert "ATTR-URL-SECRET" not in html
    assert "@click" not in html
    for secret in ("alice", "BS-1", "BAD-1", "user", "DSRC-1", "SP-4", "PART"):
        assert secret not in html
    assert 'href="https://files.example/report"' in html
    assert '<a href="">b</a>' in html
    assert "<img><div>z</div>" in html
    assert '<div title="note: plain">k</div>' in html
    assert "<div>kept text</div>" in html


@needs_chromium
def test_html_read_keeps_only_the_listed_attributes(tmp_path: Path) -> None:
    binary = os.environ[CHROMIUM_ENV]
    page = (
        '<!doctype html><html><head><base href="https://site.example/app/">'
        '<meta name="description" content="META-1"></head><body>'
        '<img id="i" data-srcset="/a.png 1x, //alice:LIST-1@cdn.example/b.png 2x" '
        'srcset="/a.png 1x, //bob:LIST-2@cdn.example/b.png 2x" src="/a.png?sig=LIST-5#f">'
        '<a id="p" href="/x?token=LIST-6#t" ping="/a //carol:LIST-3@h.example/b" '
        'style="color:red" onclick="steal(\'LIST-4\')" data-kind="card">p</a>'
        '<select id="s" data-kc-asked>ASKED-STRAY<option value="v" label="ASKED-LABEL">'
        "ASKED-OPTION</option></select>"
        # A form's named controls shadow its own members (`form.attributes`).
        '<form id="f" action="/post?csrf=FORM-1" data-x="FORM-2" onsubmit="FORM-3">'
        '<input name="attributes"><input name="removeAttributeNode">'
        '<input name="removeAttributeNS"></form>'
        '<form id="g" data-x="FORM-4"><input id="attributes"></form>'
        # Controls named for the secret-field climb's steps, and an image the document
        # exposes by that name: a climb that reads those members never ends.
        '<form id="h"><input name="parentNode"><input name="assignedSlot"></form>'
        '<img name="assignedSlot">'
        '<p title=\'{"api_key":"TITLE-1"}\' class="a [&amp;_svg]:size-4 b">q</p>'
        "</body></html>"
    )
    out = asyncio.run(
        _evaluate(
            binary, tmp_path / "allow-profile", page, f"{ops.WALKER_HTML_SOURCE}.read(null, 'html')"
        )
    )
    assert out["ok"] is True
    html = out["content"]
    for secret in ("alice", "LIST-1", "bob", "LIST-2", "carol", "LIST-3", "LIST-4", "LIST-5"):
        assert secret not in html
    for secret in ("LIST-6", "META-1", "FORM-1", "FORM-2", "FORM-3", "FORM-4", "TITLE-1"):
        assert secret not in html
    for secret in ("ASKED-STRAY", "ASKED-LABEL", "ASKED-OPTION"):
        assert secret not in html
    for dropped in ("data-srcset", "srcset", "ping", "style", "onclick", "data-kind"):
        assert f" {dropped}=" not in html
    assert " data-kc-asked=" not in html and " content=" not in html
    assert '<base><meta name="description">' in html
    assert '<img id="i" src="https://site.example/a.png">' in html
    assert '<a id="p" href="https://site.example/x">p</a>' in html
    assert '<select id="s"><option></option></select>' in html
    assert (
        '<form id="f" action="https://site.example/post"><input name="attributes">'
        '<input name="removeAttributeNode"><input name="removeAttributeNS"></form>'
        '<form id="g"><input id="attributes"></form>' in html
    )
    assert (
        '<form id="h"><input name="parentNode"><input name="assignedSlot"></form>'
        '<img name="assignedSlot">' in html
    )
    assert '<p class="a b">q</p>' in html


@needs_chromium
def test_html_read_empties_the_chosen_option_copy_a_secret_select_makes_again(
    tmp_path: Path,
) -> None:
    """A copied option that loses `selected` makes Chromium copy the newly chosen
    option into `selectedcontent`; every `selectedcontent` comes back empty, and the
    option it copies stays."""
    binary = os.environ[CHROMIUM_ENV]
    page = (
        "<!doctype html><html><body>"
        '<select id="s" name="apiToken"><button><selectedcontent></selectedcontent></button>'
        '<option>FIRST-OPTION<b title="OPTION-TITLE">FIRST-BOLD</b></option>'
        "<option selected>CHOSEN-OPTION</option></select>"
        '<select id="q" name="quantity"><button><selectedcontent></selectedcontent></button>'
        "<option>one</option><option selected>two</option></select>"
        '<select id="d" name="apiToken2"><button><selectedcontent></selectedcontent></button>'
        "<option selected disabled>CHOOSE-OPTION</option>"
        '<option><span title="LATER-TITLE">LATER-TEXT</span></option></select>'
        '<select id="z" name="size" size="2"><button><selectedcontent></selectedcontent></button>'
        '<option>one</option><option selected><span data-note="SIZE-DATA">three</span></option>'
        '</select><select id="t" name="apiToken3"><button><selectedcontent></selectedcontent></button>'
        '<option selected>DIRECT-TEXT<b title="DEEP-TITLE">DEEP-TEXT</b></option>'
        "</select></body></html>"
    )
    # The walker runs only where the page has the customizable select, so a
    # browser without it skips instead of failing on markup it parses otherwise.
    read = f"{ops.WALKER_HTML_SOURCE}.read(null, 'html')"
    expression = (
        "(function () { var c = CSS.supports('appearance', 'base-select');"
        f" return {{ customizable: c, read: c ? {read} : null }}; }})()"
    )
    both = asyncio.run(_evaluate(binary, tmp_path / "chosen-profile", page, expression))
    if not both["customizable"]:
        pytest.skip("this Chromium has no customizable select (appearance: base-select)")
    out = both["read"]
    assert out["ok"] is True
    html = out["content"]
    for secret in (
        "FIRST-OPTION",
        "OPTION-TITLE",
        "FIRST-BOLD",
        "CHOSEN-OPTION",
        "CHOOSE-OPTION",
        "LATER-TITLE",
        "LATER-TEXT",
        "SIZE-DATA",
        "DIRECT-TEXT",
        "DEEP-TITLE",
        "DEEP-TEXT",
    ):
        assert secret not in html
    assert (
        '<select id="s" name="apiToken"><button><selectedcontent></selectedcontent>'
        "</button><option><b></b></option><option></option></select>" in html
    )
    assert re.findall(r"<selectedcontent>(.*?)</selectedcontent>", html) == [""] * 5
    assert ">two</option>" in html


@needs_chromium
def test_html_read_leaves_out_text_the_page_styles_hide_so_the_token_is_masked(
    tmp_path: Path, redaction_on: None
) -> None:
    binary = os.environ[CHROMIUM_ENV]
    tokens = tuple(synth(24, seed=seed) for seed in range(7, 23))
    # `tok-tip` slots its light DOM under a hidden span, so a slotted text draws no
    # box while its light parent computes visible. `tok-vis` slots it under a span
    # with `visibility: hidden`: the text keeps its box and takes its slot's
    # visibility. Their shadow roots come from a script, not declarative shadow DOM:
    # setDocumentContent rewrites the page as `document.open` and `write` do, which
    # run scripts (see `_evaluate`) but need not attach a declarative root.
    # The closed details' summary carries the header, as a summary between the
    # header and the token would itself part them in the drawn text. The script
    # shows the popover, so the walker keeps its text; the template in it is never
    # drawn. Each `split` row parts a token, its header in its own block before it,
    # with markup `innerText` gives nothing for: an element the page does not
    # render, one it hides by `visibility` that keeps no text, white space around
    # such a block or `br`, and a slotted element no slot draws.
    split = "".join(
        f'<div>Authorization: Bearer</div><div id="{k}">{tokens[i][:12]}{hidden}'
        f"{tokens[i][12:]}</div>"
        for k, i, hidden in (
            ("i", 8, "<div hidden></div>"),
            ("j", 9, "<br hidden>"),
            ("k", 10, '<div class="copy"></div>'),
            ("l", 11, '<div class="tip">Copied!</div>'),
            ("m", 12, '<br class="tip">'),
            ("n", 13, ' <div class="tip">Copied!</div> '),
            ("o", 14, ' <br class="tip"> '),
            ("q", 15, "<tok-tip><div>Copied!</div></tok-tip>"),
        )
    )
    page = (
        "<!doctype html><html><head><style>.copy{display:none}.tip{visibility:hidden}"
        '.shown{visibility:visible}</style></head><body><p id="a">Authorization: Bearer '
        f'<span class="copy">copy </span>{tokens[0]}</p><p id="b">Authorization: Bearer '
        f'<span class="tip">copied </span>{tokens[1]}</p><p id="c">Authorization: Bearer '
        f'<span class="tip">copy <span class="shown">{tokens[2]}</span></span></p>'
        '<p id="d">Authorization: Bearer <svg class="tip"><text>Copy</text></svg>'
        f'{tokens[3]}</p><p id="e">Authorization: Bearer <tok-tip>copied </tok-tip>{tokens[4]}</p>'
        '<div id="f"><details><summary>Authorization: Bearer </summary>copied </details>'
        f'{tokens[5]}</div><p id="g">Authorization: Bearer <tok-vis>copied </tok-vis>'
        f'{tokens[6]}</p><div id="h" popover>Authorization: Bearer <template>copy </template>'
        f"{tokens[7]}</div>{split}<script>document.querySelectorAll('tok-tip').forEach("
        "function (t) { t.attachShadow({mode: 'open'}).innerHTML ="
        " '<span hidden><slot></slot></span>'; });"
        "document.querySelector('tok-vis').attachShadow({mode: 'open'}).innerHTML ="
        " '<span style=visibility:hidden><slot></slot></span>';"
        "document.getElementById('h').showPopover();</script></body></html>"
    )
    out = asyncio.run(
        _evaluate(
            binary, tmp_path / "style-profile", page, f"{ops.WALKER_HTML_SOURCE}.read(null, 'html')"
        )
    )
    assert out["ok"] is True
    raw = out["content"]
    # Every element stays, with its kept attributes; the text the page does not draw goes.
    assert f'<p id="a">Authorization: Bearer <span class="copy"></span>{tokens[0]}</p>' in raw
    assert f'<p id="b">Authorization: Bearer <span class="tip"></span>{tokens[1]}</p>' in raw
    # A child restores visibility: the wrapper's own label goes, the child's text stays.
    assert f'<span class="tip"><span class="shown">{tokens[2]}</span></span>' in raw
    assert (
        f'<p id="d">Authorization: Bearer <svg class="tip"><text></text></svg>{tokens[3]}</p>'
        in raw
    )
    # Text no shadow slot draws, and a closed details' body, go; the elements stay.
    assert f'<p id="e">Authorization: Bearer <tok-tip></tok-tip>{tokens[4]}</p>' in raw
    assert f"<details><summary>Authorization: Bearer </summary></details>{tokens[5]}" in raw
    # Slotted text under a hidden slot goes, though its host computes visible.
    assert f'<p id="g">Authorization: Bearer <tok-vis></tok-vis>{tokens[6]}</p>' in raw
    # The shown popover keeps its text; only its template's label is not drawn.
    shown = f'<div id="h" popover="">Authorization: Bearer <template>copy </template>{tokens[7]}'
    assert shown in raw
    for label in ("copy ", "copied ", ">Copy<", "Copied!"):
        assert label not in raw.replace(shown, "")
    for k, i, kept in (
        ("i", 8, '<div hidden=""></div>'),
        ("j", 9, '<br hidden="">'),
        ("k", 10, '<div class="copy"></div>'),
        ("l", 11, '<div class="tip"></div>'),
        ("m", 12, '<br class="tip">'),
        ("n", 13, ' <div class="tip"></div> '),
        ("o", 14, ' <br class="tip"> '),
        ("q", 15, "<tok-tip><div></div></tok-tip>"),
    ):
        assert f'<div id="{k}">{tokens[i][:12]}{kept}{tokens[i][12:]}</div>' in raw
    assert isinstance(out["text"], str)
    # The order ops.py `_read` runs them in.
    masked = redact_credentials(html_redaction.mask_split_credentials(raw, out["text"]))[0]
    for token in tokens:
        assert not any(token[i : i + 5] in masked for i in range(len(token) - 4)), masked


@needs_chromium
def test_html_read_empties_a_label_a_closed_shadow_root_hides(
    tmp_path: Path, redaction_on: None
) -> None:
    """No member the walker reads tells that a closed root's hidden slot draws no
    slotted text, but `innerText` leaves it out, so that text alone is emptied."""
    binary = os.environ[CHROMIUM_ENV]
    token = synth(24, seed=21)
    page = (
        "<!doctype html><html><body><p>Authorization: Bearer <tok-vis>copied </tok-vis>"
        f"{token}</p><script>document.querySelector('tok-vis').attachShadow("
        "{mode: 'closed'}).innerHTML = '<span style=visibility:hidden><slot></slot></span>';"
        "</script></body></html>"
    )
    read = f"{ops.WALKER_HTML_SOURCE}.read(null, 'html')"
    out = asyncio.run(_evaluate(binary, tmp_path / "closed-profile", page, read))
    assert out["ok"] is True
    raw = out["content"]
    assert f"<p>Authorization: Bearer <tok-vis></tok-vis>{token}</p>" in raw
    masked = redact_credentials(html_redaction.mask_split_credentials(raw, out["text"]))[0]
    assert not any(token[i : i + 5] in masked for i in range(len(token) - 4)), masked


@needs_chromium
def test_html_read_keeps_a_copy_whose_every_kind_of_drawn_text_inner_text_holds(
    tmp_path: Path,
) -> None:
    binary = os.environ[CHROMIUM_ENV]
    page = (
        "<!doctype html><html><body><p>PLAIN-TEXT</p><select><option>OPTION-ONE</option>"
        "<option>OPTION-TWO</option></select><select><button>SELECT-BUTTON</button>"
        "<option>OPTION-THREE</option></select><svg width=200 height=40><text x=0 y=20>SVG-TEXT"
        "</text></svg><math><mtext>MATH-TEXT</mtext></math><button>BUTTON-TEXT</button>"
        "<ruby>RUBY-BASE<rt>RUBY-NOTE</rt></ruby><span style=display:contents>CONTENTS-TEXT"
        "</span><span style=text-transform:uppercase>upper-text</span>"
        "<open-host>OPEN-SLOTTED</open-host><closed-host>CLOSED-SLOTTED</closed-host><script>"
        "document.querySelector('open-host').attachShadow({mode: 'open'}).innerHTML ="
        " '<b><slot></slot></b>'; document.querySelector('closed-host').attachShadow("
        "{mode: 'closed'}).innerHTML = '<i><slot></slot></i>';</script></body></html>"
    )
    read = f"{ops.WALKER_HTML_SOURCE}.read(null, 'html')"
    out = asyncio.run(_evaluate(binary, tmp_path / "drawn-profile", page, read))
    assert out["ok"] is True
    assert isinstance(out["text"], str) and "PLAIN-TEXT" in out["text"]
    # A default select draws its options alone: its button's text (or the stray
    # text an older parser leaves in its place) goes, as `innerText` leaves it out.
    assert "SELECT-BUTTON" not in out["content"], out["content"]
    for text in (
        "PLAIN-TEXT",
        "OPTION-ONE",
        "OPTION-TWO",
        "OPTION-THREE",
        "SVG-TEXT",
        "MATH-TEXT",
        "BUTTON-TEXT",
        "RUBY-BASE",
        "RUBY-NOTE",
        "CONTENTS-TEXT",
        "upper-text",
        "OPEN-SLOTTED",
        "CLOSED-SLOTTED",
    ):
        assert text in out["content"], out["content"]


#: Every kind of node a light DOM holds, and every parent a parser or a script can
#: leave a stray text in, once each: GONE- text is not drawn or sits in a protected
#: field, SHOWN- text is drawn. Each case is its own script, so one an engine refuses
#: cannot stop the others; the read's probe says each node was made.
STRAY_PAGE = """<!doctype html><html><body><p id="p">SHOWN-P</p>
<select id="s1"><option>SHOWN-OPTION-ONE</option>GONE-SELECT-TEXT</select>
<select><optgroup label="g">GONE-OPTGROUP-TEXT<option>SHOWN-OPTION-TWO</option></optgroup></select>
<table><colgroup id="cg"><col></colgroup><tr><td>SHOWN-CELL</td></tr></table>
<svg id="svg" width="200" height="20"><desc>GONE-SVG-DESC</desc><text x="0" y="15">SHOWN-SVG</text></svg>
<noscript>GONE-NOSCRIPT</noscript><textarea>GONE-TEXTAREA</textarea>
<template id="tpl">TPL-FLOOR<!--GONE-TEMPLATE-COMMENT--></template><p id="cd"></p><tok-vis id="hid"></tok-vis>
<field-host id="fh"><a href="https://site.example/GONE-SLOTTED-PATH">GONE-SLOTTED-TEXT</a></field-host>
<no-slot id="ns"><select><option>GONE-UNSLOTTED-OPTION</option></select></no-slot>
<select><option label="SHOWN-LABEL">GONE-LABELLED-TEXT</option></select><p is="x-gone-is-value">SHOWN-IS</p>
<select name="apiToken"><option is="x-gone-is-option">o</option></select>
<form><input name="removeChild"><!--GONE-FORM-COMMENT--></form>
<details id="dt" open><summary>SHOWN-SUMMARY</summary><select aria-label="pick-closed"><option>GONE-CLOSED-OPTION</option></select></details>
<script>document.getElementById('s1').prepend(Object.assign(document.createElement('button'),
{textContent: 'GONE-SELECT-BUTTON'}));</script>
<script>document.getElementById('p').append(document.createProcessingInstruction('kc', 'GONE-PI'));</script>
<script>document.getElementById('tpl').content.append(document.createProcessingInstruction('kc', 'GONE-TEMPLATE-PI'));</script>
<script>document.getElementById('cg').append('GONE-COLGROUP-TEXT');
document.getElementById('svg').append('GONE-SVG-STRAY');</script>
<script>var x = new DOMParser().parseFromString('<x/>', 'application/xml');
document.getElementById('cd').append(x.createCDATASection('SHOWN-CDATA'));
var h = document.getElementById('hid'); h.append(x.createCDATASection('GONE-CDATA-HIDDEN-SLOT'));
h.attachShadow({mode: 'closed'}).innerHTML = '<span style="visibility:hidden"><slot></slot></span>';
var f = document.getElementById('fh'); f.prepend(x.createCDATASection('GONE-CDATA-IN-FIELD'));
f.attachShadow({mode: 'open'}).innerHTML = '<div role="textbox" data-kc-asked><slot></slot></div>';</script>
<script>document.getElementById('ns').attachShadow({mode: 'open'}).innerHTML = '<b>no slot</b>';</script>
</body></html>"""


@needs_chromium
def test_html_read_leaves_out_every_kind_of_node_and_stray_text_the_page_does_not_draw(
    tmp_path: Path,
) -> None:
    binary = os.environ[CHROMIUM_ENV]
    # The select's ref is taken while its details is open, and read once it is closed.
    expression = (
        f"(function () {{ var w = {ops.WALKER_HTML_SOURCE}, d = document;"
        " var r = w.snapshot().nodes.filter(function (x) { return x.name === 'pick-closed'; });"
        " d.getElementById('dt').open = false; var out = w.read(null, 'html');"
        " out.closed = r.length ? w.read(r[0].ref, 'html') : null;"
        " out.probe = [d.getElementById('p').lastChild.nodeType,"
        " d.getElementById('cd').firstChild.nodeType, d.getElementById('hid').firstChild.nodeType,"
        " d.getElementById('fh').firstChild.nodeType, d.getElementById('s1').lastChild.nodeType,"
        " d.getElementById('tpl').content.lastChild.nodeType]; return out; })()"
    )
    out = asyncio.run(_evaluate(binary, tmp_path / "stray-profile", STRAY_PAGE, expression))
    assert out["ok"] is True
    # A processing instruction, three CDATA sections, the stray select text and the PI in template content.
    assert out["probe"] == [7, 4, 4, 4, 3, 7], out["probe"]
    html = out["content"]
    assert "GONE-" not in html, html
    # The parser keeps an element's is value, which the serializer writes when no is attribute is left.
    assert "x-gone-is" not in html, html
    closed = out["closed"]
    assert closed is not None, "the snapshot gave the select in the open details no ref"
    assert closed["content"] == '<select aria-label="pick-closed"><option></option></select>'
    for text in (
        "SHOWN-P",
        "SHOWN-SUMMARY",
        "SHOWN-LABEL",
        "SHOWN-IS",
        "SHOWN-OPTION-ONE",
        "SHOWN-OPTION-TWO",
        "SHOWN-CELL",
        "SHOWN-SVG",
        "SHOWN-CDATA",
    ):
        assert text in html, html
    # The decision's floor: template content keeps its text, with only the gateway's redaction.
    assert '<template id="tpl">TPL-FLOOR</template>' in html, html


@needs_chromium
def test_html_read_of_a_frame_ref_resolves_against_the_frame_base_url(tmp_path: Path) -> None:
    binary = os.environ[CHROMIUM_ENV]
    # The frame is written in place, so it is same-origin and ready before the
    # walker runs, and its own <base> differs from the top page's.
    page = (
        '<!doctype html><html><head><base href="https://site.example/app/"></head>'
        '<body><iframe id="f"></iframe><script>'
        "var d = document.getElementById('f').contentDocument; d.open();"
        'd.write(\'<base href="https://site.example/app/frame/">'
        '<a href="next.html">frame link</a>\'); d.close();'
        "</script></body></html>"
    )
    expression = (
        f"(function () {{ var w = {ops.WALKER_HTML_SOURCE};"
        " var n = w.snapshot().nodes.filter(function (x) { return x.name === 'frame link'; });"
        " return n.length ? w.read(n[0].ref, 'html') : null; })()"
    )
    out = asyncio.run(_evaluate(binary, tmp_path / "frame-profile", page, expression))
    assert out is not None, "the snapshot gave the frame's link no ref"
    assert out["content"] == '<a href="https://site.example/app/frame/next.html">frame link</a>'


@needs_chromium
def test_html_read_of_a_frame_ref_empties_its_text_once_the_frame_is_hidden(tmp_path: Path) -> None:
    binary = os.environ[CHROMIUM_ENV]
    # Each frame is written in place, so it is same-origin and ready before the walker runs.
    page = (
        '<!doctype html><html><body><iframe id="f"></iframe><div id="wrap"><iframe id="g"></iframe></div>'
        "<script>['f', 'g'].forEach(function (id) {"
        " var d = document.getElementById(id).contentDocument; d.open();"
        " d.write('<a href=\"https://site.example/' + id + '\">frame ' + id + '</a>'); d.close(); });"
        "</script></body></html>"
    )
    # Each ref is taken while its frame is shown and read once the parent page hides the frame:
    # the root's ancestors outside its own document count too, the frame element's visibility too.
    expression = (
        f"(function () {{ var w = {ops.WALKER_HTML_SOURCE}, d = document, refs = {{}};"
        " w.snapshot().nodes.forEach(function (x) { refs[x.name] = x.ref; });"
        " d.getElementById('f').style.visibility = 'hidden';"
        " d.getElementById('wrap').style.display = 'none';"
        " return ['frame f', 'frame g'].map(function (n) { return refs[n] ? w.read(refs[n], 'html') : null; });"
        " })()"
    )
    out = asyncio.run(_evaluate(binary, tmp_path / "hidden-frame-profile", page, expression))
    assert None not in out, "the snapshot gave a frame's link no ref"
    assert [r["content"] for r in out] == [
        '<a href="https://site.example/f"></a>',
        '<a href="https://site.example/g"></a>',
    ], out
