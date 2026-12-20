"""Redact a support-bundle value kept under a credential name the shared table does not list.

The shared redaction reads a credential under a name its table lists, matched by
equality, and ``diagnostics._EXTRA_REDACTIONS`` adds a fixed header list. A bundle is
meant for a public issue, so :func:`redact_names` also redacts the value of:

- an ``X-...`` header whose name ends in a credential word, such as ``X-Acme-Key``;
- an ``env``, ``headers`` or ``*_headers`` (``http_headers``) object, as an MCP
  server's settings write it;
- an upper-case name with a credential suffix, such as ``ACME_CLIENT_KEY`` or
  ``_ACME_TOKEN``, set with ``=``, ``:``, ``:=``, ``::=``, ``?=``, ``+=`` or ``=>``
  (``==`` compares when a blank, a quote, another ``=`` or the line end follows it);
- a quoted member named ``passphrase`` or ending in ``_token``, ``_secret``,
  ``_password`` or ``_passwd``, such as ``"bot_token"`` or ``b'bot_token'``;
- the ``key=`` URL parameter after ``?``, ``&`` or ``;`` (so also after ``&amp;``,
  ``&#38;`` or ``&#x26;``), or after ``x26`` or ``u0026`` (``\\x26``, ``\\u0026``).

A quoted name is read whole, to the next quote of its kind on its line, and only its
suffix (and a header's ``X-``) is tested, so a blank or an escape in it does not hide it.
The rules then read again, taking no name that holds a quote and a separator, so a member
inside a quoted span of the other quote kind is found too. A header or a member is set
with ``:``, ``=`` or ``=>``; a quoted name may close a subscript before a separator
other than ``:`` (``os.environ["ACME_TOKEN"] = ...``). A blank may be an escaped tab,
and around a quoted name's separator a line break, raw or escaped, may come, so its value
can be on the next line.
Every rule, and every rule of ``_EXTRA_REDACTIONS`` the caller passes, reads the text as
written, and all their values are replaced together.

A value starts after the separator and the blanks. After a quoted name, a value that is
one clear item (a string with no quote or backslash in it, or one word, then a comma, a
semicolon, a closing bracket or a line break, raw or escaped), is not empty and does not
start with ``#``, ``|``, ``>``, ``&`` or ``!`` is replaced alone. Any other value, under
any name, is replaced to the end of its log record: up to the next line that starts, past
any colour codes, with a time, a date, a ``[LEVEL]`` tag, a kiro-cli JSON event or the
line of ``=`` that opens a crash report, or to the end of the text. After a quoted name, a
replacement with no quotes of its own is written in the name's quotes. An env or headers
object is replaced from its ``{`` to its record end; one whose ``{`` ends its line, or an
empty ``{}``, is not matched. A ``key=`` value runs to the next blank or quote.

Every name rule keeps an earlier pass's tag; an unquoted JSON ``null``, ``true`` or
``false`` (Python's ``None``, ``True`` or ``False``); and a one-line value the shared
classifier reads whole as an Identifier, such as an AWS access key ID, except a URL
(``url.structure``, ``commit.permalink``) and a Git object name (``git.object_name``).
A rule of ``_EXTRA_REDACTIONS`` keeps none of them. A value that still holds an earlier
pass's tag (``Bearer [REDACTED: credential]``) is replaced but not counted again.
"""

from __future__ import annotations

import re

_TAG = "[REDACTED"
_REPLACEMENT = "[REDACTED]"
_QUOTES = "\"'"
_KEPT_LITERALS = frozenset({"null", "true", "false", "None", "True", "False"})
_TAG_ONLY = re.compile(r"\[REDACTED[^\[\]\n]*\]")
_URL_RULES = frozenset({"url.structure", "commit.permalink"})  # whole-URL rows; see _keeps
#: A quote after 0, 1, 3 or 7 backslashes opens a string 0 to 3 serialisations deep.
_MAX_ESCAPES = 7


def _keeps(value: str, quoted: bool) -> bool:
    """Whether a value stays as written (see the module docstring)."""
    if not value or (not quoted and value in _KEPT_LITERALS) or _TAG_ONLY.fullmatch(value):
        return True
    if "\n" in value:
        return False  # not one Identifier, so the classifier is not asked
    # Deferred: the package builds its rule table on first use (see its docstring).
    from kiro_crew.security.redaction_structured import IDENTIFIER, redact
    from kiro_crew.security.redaction_structured.model import LABEL_BEATS_RULES

    # A row in LABEL_BEATS_RULES reads only an alphabet and a length, and a credential
    # label beats it; every rule here read such a label, and under one a URL is the secret.
    beaten = LABEL_BEATS_RULES | _URL_RULES
    return any(
        start == 0 and end == len(value) and tier == IDENTIFIER and rule not in beaten
        for start, end, rule, tier in redact(value)[1]
    )


class _Redactor:
    """Collects the replacements the rules find in one text, and counts them. A value may
    be added inside or across one added before: values that overlap are replaced as one."""

    def __init__(self, text: str) -> None:
        self.text = text
        self._spans: list[tuple[int, int, str]] = []

    def value(self, start: int, end: int, quote: str = "") -> None:
        """Replace ``text[start:end]``, inside *quote* when the value had none of its own.

        A string's contents start after its quote; any other value starts after a
        separator, a blank or ``{``, so a quote before *start* says the value was quoted.
        """
        if not _keeps(self.text[start:end], start > 0 and self.text[start - 1] in _QUOTES):
            self._spans.append((start, -end, quote))

    def span(self, start: int, end: int) -> None:
        """Replace ``text[start:end]`` whatever it holds."""
        self._spans.append((start, -end, ""))

    def _merged(self) -> list[tuple[int, int, str]]:
        merged: list[tuple[int, int, str]] = []
        for start, neg_end, quote in sorted(self._spans):
            if merged and start < merged[-1][1]:
                if -neg_end > merged[-1][1]:
                    merged[-1] = (merged[-1][0], -neg_end, merged[-1][2])
                continue
            merged.append((start, -neg_end, quote))
        return merged

    @property
    def count(self) -> int:
        return sum(_TAG not in self.text[start:end] for start, end, _ in self._merged())

    def result(self) -> str:
        parts: list[str] = []
        done = 0
        for start, end, quote in self._merged():
            parts += [self.text[done:start], quote + _REPLACEMENT + quote]
            done = end
        return "".join(parts) + self.text[done:]


#: A blank, or a tab escaped as a JSON string writes it (``\t``, ``\\t`` one string deeper).
_BLANK = rf"(?:[ \t]|\\{{1,{_MAX_ESCAPES}}}t)"
#: ``"env": {...}`` / ``'headers': {...}`` / ``http_headers = {...}``.
_CONFIG_OBJECT = re.compile(
    r"(?i)(?:(?<![\w-])|(?<=\\[nrt]))(?:env|(?:\w*_)?headers)"
    rf"\\{{0,{_MAX_ESCAPES}}}[\"']?{_BLANK}*[:=]{_BLANK}*\{{"
    rf"(?!(?:{_BLANK}|\\{{1,{_MAX_ESCAPES}}}[nr]|\r)*(?:\}}|\n|\Z))"
)
#: A ``key=`` parameter and its value (group ``v``), which may open with an earlier pass's
#: tag and ends at a blank, a quote or the backslashes before a quote.
_KEY_PARAM = re.compile(
    rf"(?i:(?:(?<=[?&;])|(?<=x26)|(?<=u0026))key)=(?P<v>(?:{_TAG_ONLY.pattern})?"
    r"(?:[^\s\"'\\]|(?>\\+)(?![\"']))*)"
)


def _line_end(text: str, at: int) -> int:
    end = text.find("\n", at)
    return len(text) if end < 0 else end


def _trimmed(text: str, at: int, end: int) -> int:
    """*end* less the whitespace before it, back to *at*."""
    return at + len(text[at:end].rstrip())


def _named(name: str, sep: str, flags: int = 0) -> re.Pattern[str]:
    """*name*, its optional closing quote (group ``nq``) and a subscript's ``]`` after it
    when a separator other than ``:`` follows, *sep* (group ``sep``) and blanks around
    it; around a quoted name's separator, line breaks too, raw or escaped."""
    breaks = rf"(?:\s|\\{{1,{_MAX_ESCAPES}}}[nrt])*"
    gap = rf"(?(nq){breaks}|{_BLANK}*)"
    return re.compile(
        rf"{name}(?:(?P<nq>\\{{0,{_MAX_ESCAPES}}}[\"'])(?:{_BLANK}*\](?={breaks}(?!:){sep}))?)?"
        rf"{gap}(?P<sep>{sep}){gap}",
        flags,
    )


#: A quoted header or member name starts outside a word or after ``\n``, ``\r``, ``\t``;
#: ``b'`` may lead.
_NAME_START = r"(?:(?<![\w-])|(?<=\\[nrt]))(?:[bBrRuU]{1,2}(?=\\?[\"']))?"
#: A character of an HTTP field name (RFC 9110 ``tchar``) less ``'``, which can quote one.
_TCHAR = r"[a-z0-9!#$%&*+.^_`|~-]"
_CREDENTIAL_WORD = "(?:auth|authorization|key|token|secret|password|signature)"
#: A character of a quoted name (group ``q``). The whole reading takes any character but
#: the closing quote. The inner reading also refuses a quote that a separator follows, so
#: it takes no name that holds a member, and finds that member on its own.
_SPAN_CHAR = r"(?:(?!(?P=q))[^\r\n])"
_NAME_CHAR = rf"(?:(?!(?P=q)|[\"']{_BLANK}*(?::|=>|=(?!=)))[^\r\n])"


def _header(name_char: str) -> re.Pattern[str]:
    """An ``X-`` header name: quoted, read with *name_char*, or unquoted, in tchars.

    An unquoted name starts where a run of tchars does, and its ``X-`` is the last one
    after a punctuation tchar (``foo.X-Acme-Key``), taken atomically: each run is read
    once, whatever its length."""
    return _named(
        rf"(?:{_NAME_START}\\?(?P<q>[\"'])x-{name_char}*?"
        rf"{_CREDENTIAL_WORD}(?=\\{{0,7}}(?P=q))"
        rf"|(?:(?<!{_TCHAR})|(?<=\\[nrt]))\\?[\"']?(?>(?:{_TCHAR}*[!#$%&*+.^`|~])?x-)"
        rf"{_TCHAR}*{_CREDENTIAL_WORD}(?!{_TCHAR}))",
        "(?:=>|=(?!=)|:)",
        re.IGNORECASE,
    )


def _member(name_char: str) -> re.Pattern[str]:
    """A quoted member name read with *name_char*."""
    return _named(
        _NAME_START + rf"\\?(?P<q>[\"'])(?:passphrase|{name_char}*"
        r"_(?:secret|password|passwd|token))(?=\\{0,7}(?P=q))",
        "(?:=>|=(?!=)|:)",
        re.IGNORECASE,
    )


#: ``==`` compares when a blank, a quote, another ``=`` or the line end follows it.
_COMPARES = rf"=(?:[ \t\r\n=\"']|\\{{1,{_MAX_ESCAPES}}}[\"'nrt]|$)"
_UPPER_CASE = _named(
    r"(?<![A-Z0-9_])\\?[\"']?_*[A-Z][A-Z0-9_]*"
    r"_(?:KEY|PASS|PASSWD|PASSWORD|PASSPHRASE|SECRET|TOKEN|CREDENTIALS?|AUTH)(?![A-Za-z0-9_])",
    rf"(?:=>|::=|[:?+]?=(?!{_COMPARES})|:)",
)
#: The name rules in order: the quoted names are read whole, then with the inner reading.
_NAME_RULES = (
    _header(_SPAN_CHAR),
    _UPPER_CASE,
    _member(_SPAN_CHAR),
    _header(_NAME_CHAR),
    _member(_NAME_CHAR),
)


#: What follows a value's first item, past blanks, when that item is the whole value.
_ITEM_END = re.compile(rf"{_BLANK}*(?:[,;)\]}}\r\n]|\\{{1,{_MAX_ESCAPES}}}[nr]|$)")
#: One clear item: a string with no quote or backslash in it (group ``s``), or one word
#: that an earlier pass's tag may open (group ``b``), then the item end.
_CLEAR = re.compile(
    r"(?:(?P<q>\\*[\"'])(?P<s>[^\"'\\\r\n]*)(?P=q)"
    rf"|(?P<b>(?:{_TAG_ONLY.pattern})?[^\s,{{}}(\[\]\"'\\]*))(?={_ITEM_END.pattern})"
)
#: What a clear item may not start with: a comment, a YAML block, an anchor or a tag.
_OPENERS = ("#", "|", ">", "&", "!")
#: Colour codes at a line's start, their ESC removed.
_COLOUR = re.compile(r"^(?:\[[0-9;]*m)+")
#: A gateway.log time of day, a kiro-chat.log ``[LEVEL]`` tag, or the line of 72 ``=``
#: that opens a crash.log report.
_RECORD_LEAD = re.compile(r"\d{2}:\d{2}:\d{2}[ \t,.]|\[[A-Z]+\] |={72}\r?\Z")


def _record_end(text: str, at: int) -> int:
    """The line break before the next line that starts a log record, or the text end."""
    # Imported here: diagnostics imports this module.
    from kiro_crew.diagnostics import _record_timestamp

    end = _line_end(text, at)
    while end < len(text):
        after = _line_end(text, end + 1)
        line = _COLOUR.sub("", text[end + 1 : after], count=1)
        if _RECORD_LEAD.match(line) or _record_timestamp(line) is not None:
            break
        end = after
    return end


def _named_pass(text: str, rule: re.Pattern[str], redactor: _Redactor) -> None:
    """Add one rule's values to *redactor*; a name whose value starts in one already
    taken is passed over."""
    done = 0
    for m in rule.finditer(text):
        at = m.end()
        if at <= done:
            continue
        quote = m["nq"] or ""
        clear = None if not quote or text.startswith(_OPENERS, at) else _CLEAR.match(text, at)
        if clear and (clear["s"] or clear["b"]):
            if clear["b"] is None:
                redactor.value(*clear.span("s"))
            else:
                redactor.value(*clear.span("b"), quote)
            done = clear.end()
            continue
        done = _record_end(text, at)
        redactor.value(at, _trimmed(text, at, done), quote)


#: The caller's ``(pattern, replacement)`` rules, ``diagnostics._EXTRA_REDACTIONS``.
_Rules = tuple[tuple[re.Pattern[str], str], ...]


def _shared_spans(text: str, extra: _Rules) -> list[tuple[int, int]]:
    """Where :func:`diagnostics._scrub` replaces *text* with the rules *extra*. A rule there
    reads the text the rules before it wrote, so here it passes over a match that starts
    in a span an earlier rule took and searches again from that span's end."""
    taken: list[tuple[int, int]] = []
    for pattern, _ in extra:
        found: list[tuple[int, int]] = []
        k = at = 0
        while (m := pattern.search(text, at)) is not None:
            while k < len(taken) and taken[k][1] <= m.start():
                k += 1
            if k < len(taken) and taken[k][0] <= m.start():
                at = taken[k][1]
                continue
            found.append((m.end(1) if pattern.groups else m.start(), m.end()))
            at = max(m.end(), m.start() + 1)
        merged: list[tuple[int, int]] = []
        for start, end in sorted(taken + found):
            if merged and start < merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        taken = merged
    return taken


def redact_names(text: str, extra: _Rules = ()) -> tuple[str, int]:
    """Apply the rules in the module docstring and *extra*; return ``(clean, values redacted)``.

    *extra* are the caller's rules (``diagnostics._EXTRA_REDACTIONS``): each match, past
    its first group when it has one, is replaced whatever it holds. Every rule reads the
    text as given, so a replacement to a record end cannot remove a name that
    another rule reads with its value on a later line."""
    redactor = _Redactor(text)
    for start, end in _shared_spans(text, extra):
        redactor.span(start, end)
    done = 0
    for m in _CONFIG_OBJECT.finditer(text):
        if m.start() < done:
            continue
        done = _record_end(text, m.end())
        redactor.value(m.end(), _trimmed(text, m.end(), done))
    for rule in _NAME_RULES:
        _named_pass(text, rule, redactor)
    for m in _KEY_PARAM.finditer(text):
        redactor.value(*m.span("v"))
    return redactor.result(), redactor.count
