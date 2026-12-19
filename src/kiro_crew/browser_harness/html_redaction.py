"""Credentials an html ``read`` hides from the redactor behind its own tags.

A page can draw a credential, or the header that names one, in pieces: syntax
highlighting puts ``Bearer`` and the token in their own ``<span>``, and a block, a
``<wbr>``, white space or an element the page does not draw can part them in the
markup while the browser draws them as one. Markup holds no styles, so no reading of
it can tell what the page draws. The walker sends the read root's ``innerText``, the
browser's own drawn text, beside the html; here the redactor's plan runs on that text,
and each secret value it plans is found in the markup's flat reading and rewritten
there. The redactor alone decides what is a credential; this module only finds its
values in the markup.

The flat reading is the markup's text pieces (data and character references) in
document order with the tags taken out, every white space, soft hyphen and zero-width
character removed, and ``template`` content left out: it is never drawn, so a template
between two pieces of a value would split it. A value is compared the same way, its
white space removed, and both sides are lower-cased code point for code point, every
sigma read as ``σ`` and U+0130 as ``i`` (``text-transform`` changes the drawn case, not
the markup's). Every occurrence of it is rewritten: the first piece takes the span's
tag, every other piece goes, the tags between them stay, white space between two pieces
with no tag between them goes with them, and a character reference is taken whole. A
short value can match ordinary text too; masking that text is the safe side.

Only text is searched: attribute values and ``template`` content get only the
gateway's own redaction, as the decision's floor states. The whole result is the
"unavailable" tag when the text is not a string, when the redactor will not read a
stretch of it, when it plans more than ``MAX_MASKED_VALUES`` distinct values or the
markup's text holds more than ``MAX_MASKED_CHARS`` characters of them, or when the
markup's text holds a value it plans fewer times than the text does (both compared as
above): the browser draws that value there, so the markup holds it in a form this
search cannot see, or has lost it (the walker empties a secret field's text, or cut the
html before it). So ``ops.py`` runs this before its URL pass masks a value inside a
URL.
"""

from __future__ import annotations

import bisect
import html
import re
from array import array
from html.parser import HTMLParser

from kiro_crew.security.redaction import REDACTION_UNAVAILABLE_TAG, _credential_redaction_plan

#: What the flat reading leaves out, as the walker's ``norm`` does.
_UNSEEN = "\\s\u00ad\u200b-\u200d\u2060"
_UNSEEN_RUN = re.compile(f"[{_UNSEEN}]+")
_SEEN_RUN = re.compile(f"[^{_UNSEEN}]+")

#: The most distinct values, and the most characters in all, one html read masks:
#: each value costs a scan of the markup and each masked character up to one edit, so
#: a page past either is withheld.
MAX_MASKED_VALUES = 256
MAX_MASKED_CHARS = 200_000

#: U+0130 is the one code point ``lower`` grows, and a capital sigma the one it lowers
#: by context (a final one), so both are taken out first.
_FOLD = str.maketrans({"\u0130": "i", "\u03a3": "\u03c3", "\u03c2": "\u03c3"})


def _fold(s: str) -> str:
    return s.translate(_FOLD).lower()


class _TextRuns(HTMLParser):
    """The text of serialized html in document order, in pieces: piece ``k`` spans
    ``markup[starts[k]:ends[k]]``, and ``refs[k]`` is its text when it is a character
    reference. Text inside ``template`` content is not a piece."""

    def __init__(self, markup: str) -> None:
        super().__init__(convert_charrefs=False)
        self.markup = markup
        self.starts, self.ends = array("q"), array("q")
        self.refs: dict[int, str] = {}
        self._lines = array("q", [0])
        self._lines.extend(line.end() for line in re.finditer("\n", markup))
        self._templates = 0
        self.feed(markup)
        self.close()

    def set_cdata_mode(self, *args: object, **kwargs: object) -> None:
        # Serialized html escapes ``<`` but in raw-text bodies, which the walker empties.
        pass

    def _here(self) -> int:
        line, column = self.getpos()
        return self._lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "template":
            self._templates += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "template" and self._templates:
            self._templates -= 1

    def handle_data(self, data: str) -> None:
        start = self._here()
        # A run the parser did not take verbatim from here cannot be mapped back.
        if data and not self._templates and self.markup.startswith(data, start):
            self.starts.append(start)
            self.ends.append(start + len(data))

    def handle_entityref(self, name: str) -> None:
        self._reference("&" + name)

    def handle_charref(self, name: str) -> None:
        self._reference("&#" + name)

    def _reference(self, head: str) -> None:
        start = self._here()
        if self._templates or not self.markup.startswith(head, start):
            return
        end = start + len(head)
        if self.markup.startswith(";", end):
            end += 1
        self.refs[len(self.starts)] = html.unescape(self.markup[start:end])
        self.starts.append(start)
        self.ends.append(end)


class _Flat:
    """The flat reading of *runs*, in chunks: chunk ``j`` starts at ``at[j]`` in
    ``text`` and comes from piece ``piece[j]``, at ``src[j]`` in the markup (a
    reference's chunk stands for the whole reference)."""

    def __init__(self, runs: _TextRuns) -> None:
        chunks: list[str] = []
        self.at, self.src, self.piece = array("q"), array("q"), array("q")
        size = 0
        for k, (start, end) in enumerate(zip(runs.starts, runs.ends)):
            ref = runs.refs.get(k)
            found = (
                [(start, _UNSEEN_RUN.sub("", ref))]
                if ref is not None
                else [(m.start(), m.group()) for m in _SEEN_RUN.finditer(runs.markup, start, end)]
            )
            for src, chunk in found:
                if chunk:
                    self.at.append(size)
                    self.src.append(src)
                    self.piece.append(k)
                    chunks.append(chunk)
                    size += len(chunk)
        self.text = "".join(chunks)

    def spans(self, runs: _TextRuns, low: int, high: int) -> list[list[int]]:
        """The markup spans ``text[low:high]`` came from, in order, one per run of
        pieces with no tag between them: each from its first character to its last."""
        spans: list[list[int]] = []
        j = bisect.bisect_right(self.at, low) - 1
        while j < len(self.at) and self.at[j] < high:
            k, shift = self.piece[j], self.src[j] - self.at[j]
            if k in runs.refs:
                start, end = runs.starts[k], runs.ends[k]
            else:
                stop = self.at[j + 1] if j + 1 < len(self.at) else high
                start, end = shift + max(low, self.at[j]), shift + min(high, stop)
            if spans and runs.markup.find("<", spans[-1][1], start) < 0:
                spans[-1][1] = end
            else:
                spans.append([start, end])
            j += 1
        return spans


def mask_split_credentials(markup: str, text: object = "") -> str:
    """*markup* with every occurrence of each secret value the redactor plans for
    *text*, the page's drawn text, found in the markup's flat reading and rewritten
    in place; the "unavailable" tag alone in the cases the module docstring names."""
    if not isinstance(text, str):
        return REDACTION_UNAVAILABLE_TAG
    plan = _credential_redaction_plan(text)[0]
    if any(tag == REDACTION_UNAVAILABLE_TAG for _, _, tag in plan):
        return REDACTION_UNAVAILABLE_TAG
    values = {_fold(_UNSEEN_RUN.sub("", text[low:high])): tag for low, high, tag in plan}
    values.pop("", None)
    if len(values) > MAX_MASKED_VALUES:
        return REDACTION_UNAVAILABLE_TAG
    if not values:
        return markup
    runs = _TextRuns(markup)
    flat = _Flat(runs)
    seen, drawn = _fold(flat.text), _fold(_UNSEEN_RUN.sub("", text))
    edits: list[tuple[int, int, str]] = []
    chars = MAX_MASKED_CHARS
    for value, tag in values.items():
        starts = _finds(seen, value, chars // len(value))
        # At least once: a fold that read the value apart from its text withholds.
        if starts is None or len(starts) < max(1, drawn.count(value)):
            return REDACTION_UNAVAILABLE_TAG
        chars -= len(starts) * len(value)
        for at in starts:
            for n, (start, end) in enumerate(flat.spans(runs, at, at + len(value))):
                edits.append((start, end, "" if n else tag))
    return _splice(markup, edits) if edits else markup


def _finds(text: str, value: str, most: int) -> list[int] | None:
    """Where *value* starts in *text*, each found after the end of the last; ``None``
    when there are more than *most*."""
    starts: list[int] = []
    at = text.find(value)
    while at >= 0:
        if len(starts) == most:
            return None
        starts.append(at)
        at = text.find(value, at + len(value))
    return starts


def _splice(markup: str, edits: list[tuple[int, int, str]]) -> str:
    """*markup* with each ``(start, end, new)`` edit made once, left to right.

    Where two values' edits overlap, the one starting first stands and the other only
    extends what it removes.
    """
    out: list[str] = []
    cursor = 0
    for start, end, new in sorted(edits, key=lambda edit: (edit[0], -edit[1], not edit[2])):
        if end <= cursor:
            continue
        if start >= cursor:
            out += [markup[cursor:start], new]
        cursor = end
    out.append(markup[cursor:])
    return "".join(out)
