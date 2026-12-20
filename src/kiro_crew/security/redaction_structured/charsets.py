"""Named character sets and the scanning helpers built on them.

Every helper reads text with ``str`` methods only (``find``, ``lstrip``, ``rstrip``,
``startswith``), which run in C, so a scan costs a bounded number of linear passes.
"""

from __future__ import annotations

import string
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from kiro_crew.default_ignorable import DEFAULT_IGNORABLE

from .model import SECRET, Hit

DIGITS = string.digits
UPPER = string.ascii_uppercase
LOWER = string.ascii_lowercase
ALNUM = UPPER + LOWER + DIGITS
#: The characters and the longest length of a known key's name.
KEY_CHARS = ALNUM + "_-."
KEY_MAX = 64

ALPHABETS: dict[str, str] = {
    "base62": DIGITS + UPPER + LOWER,
    "b64url": ALNUM + "-_",
    "b64std": ALNUM + "+/",
    "hex_lower": DIGITS + "abcdef",
    "hex_any": DIGITS + "abcdefABCDEF",
    "upper_digit": UPPER + DIGITS,
    "slack": ALNUM + "-",
    "digits": DIGITS,
    "upper_space": UPPER + " ",
    "hex_any_dash": DIGITS + "abcdefABCDEF-",
}

BOUNDARIES: dict[str, str] = {
    "word": ALNUM + "_",
    "word_dash": ALNUM + "_-",
    "word_dash_dot": ALNUM + "_.-",
    "aws_key_id_left": ALNUM + "+/_-",
    "aws_key_id_right": ALNUM + "+=_-",
    "b64std": ALNUM + "+/",
    "b64std_pad": ALNUM + "+/=",
    "b64url": ALNUM + "-_",
    "b64url_dot": ALNUM + "-_.",
    # Before a Telegram bot id: a digit (the id would be longer), and the ``:`` or ``/``
    # that ends an ARN's account or resource field.
    "telegram_left": DIGITS + ":/",
}

B64STD = ALPHABETS["b64std"]
B64STD_SET = frozenset(B64STD)
B64URL = ALPHABETS["b64url"]
B64URL_SET = frozenset(B64URL)
B64URL_DOT = B64URL + "."
B64URL_DOT_SET = frozenset(B64URL_DOT)
WORD_DASH_SET = frozenset(BOUNDARIES["word_dash"])

#: Non-ASCII letters that case-insensitive matching equates with an ASCII one (dotted
#: and dotless i, long s, Kelvin sign): a name spelled with one reads as the ASCII name,
#: so ``Author\u0131zation`` cannot hide a header. Each folds to ONE character.
_ASCII_FOLDS = {"\u0130": "i", "\u0131": "i", "\u017f": "s", "\u212a": "k"}
_ASCII_LOWER = str.maketrans({**dict(zip(UPPER, LOWER, strict=True)), **_ASCII_FOLDS})

# Lookups derived from a rows tuple, built once per (rows, builder) and reused on every
# call; keyed by identity and checked against the rows object itself.
_CACHE: dict[Callable[..., Any], dict[int, tuple[object, Any]]] = {}
_CACHE_MAX = 16


#: The last (rows, value) each builder returned: the common case is one table, so one
#: lookup and an identity test answer most calls.
_LAST: dict[Callable[..., Any], tuple[object, Any]] = {}


def cached(rows: object, build: Callable[[Any], Any]) -> Any:
    last = _LAST.get(build)
    if last is not None and last[0] is rows:
        return last[1]
    value = _cached(rows, build)
    _LAST[build] = (rows, value)
    return value


def _cached(rows: object, build: Callable[[Any], Any]) -> Any:
    per = _CACHE.get(build)
    if per is None:
        per = _CACHE[build] = {}
    got = per.get(id(rows))
    if got is not None and got[0] is rows:
        return got[1]
    if len(per) >= _CACHE_MAX:
        per.clear()
    value = build(rows)
    per[id(rows)] = (rows, value)
    return value


#: ``A``-``Z`` to ``a``-``z`` over UTF-8 bytes. A byte below 0x80 is only ever an ASCII
#: character there, so no byte of a wider character is changed.
_ASCII_LOWER_BYTES = bytes.maketrans(UPPER.encode(), LOWER.encode())


def ascii_lower(text: str) -> str:
    """Lower ASCII letters (and :data:`_ASCII_FOLDS`), so every index of the copy
    matches the original."""
    if text.isascii():
        # Same result for ASCII text, without a per-character table lookup.
        return text.lower()
    # ``text.translate(_ASCII_LOWER)`` looks each character up one at a time outside
    # ASCII. The same copy, in C: the letters lowered over the UTF-8 bytes, then
    # each fold (one character for one) replaced where it occurs.
    raw = text.encode("utf-8", "surrogatepass").translate(_ASCII_LOWER_BYTES)
    text = raw.decode("utf-8", "surrogatepass")
    for fold, ascii_char in _ASCII_FOLDS.items():
        if fold in text:
            text = text.replace(fold, ascii_char)
    return text


#: The full-width forms block (``！`` to ``～``) and the ideographic space, mapped to the
#: ASCII character NFKC gives each: one character for one, so indices are kept.
_WIDE_FOLD = {**{c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}, 0x3000: 0x20}
#: The UTF-8 lead pairs of ``U+FF00``-``U+FF3F`` and ``U+FF40``-``U+FF7F``: every
#: full-width form :data:`_WIDE_FOLD` changes starts with one of them.
_WIDE_LEADS = (b"\xef\xbc", b"\xef\xbd")


def _may_fold_wide(text: str) -> bool:
    """Whether *text* may hold a character :data:`_WIDE_FOLD` changes (a C scan)."""
    if "\u3000" in text:
        return True
    raw = text.encode("utf-8", "surrogatepass")
    return any(lead in raw for lead in _WIDE_LEADS)


def fold_wide(text: str) -> str:
    """*text* with full-width ASCII forms (``ｐａｓｓｗｏｒｄ``, ``：``, ``＝``) read as
    ASCII, so every index of the copy matches the original."""
    if text.isascii() or not _may_fold_wide(text):
        return text
    return text.translate(_WIDE_FOLD)


def breaks_word(c: str) -> bool:
    """Whether the non-ASCII character *c* separates words the way a blank does.

    Chinese and Japanese text, and its punctuation, sit where English puts a blank;
    every anchor literal and credential is ASCII, so such a character cannot be inside
    one. A character a label match reads as an ASCII letter or digit stays inside the
    word: ``ſ`` (``s`` under :func:`ascii_lower` and a case-blind regex) and a full-width
    letter (:func:`fold_wide`). So does a default-ignorable character (``U+200B``): it
    renders as nothing, and the credential plan reads a token through it.
    """
    if c.isascii() or ord(c) in DEFAULT_IGNORABLE:
        return False
    wide = fold_wide(c)
    if wide.isascii():
        return not (wide.isalnum() or wide == "_")
    return not any(f.isascii() for f in (ascii_lower(c), c.casefold(), c.lower(), c.upper()))


def run_end(text: str, start: int, chars: str, cap: int | None = None) -> int:
    """End of the run of ``chars`` that starts at ``start``, read at most ``cap`` long."""
    n = len(text)
    limit = n if cap is None else min(n, start + cap)
    pos = start
    while pos < limit:
        stop = min(limit, pos + 4096)
        chunk = text[pos:stop]
        rest = chunk.lstrip(chars)
        if rest:
            return pos + len(chunk) - len(rest)
        pos = stop
    return limit


def run_start(text: str, end: int, chars: str, cap: int) -> int:
    """Start of the run of ``chars`` that ends at ``end``, read at most ``cap`` long."""
    lo = max(0, end - cap)
    chunk = text[lo:end]
    return end - (len(chunk) - len(chunk.rstrip(chars)))


_HEX = frozenset(ALPHABETS["hex_any"])
# The backslashes before an escape are counted up to this odd number, which the
# stream's look-behind holds, so a stream reads a longer run as whole text does.
_BACKSLASHES_MAX = 63
# How long a held value before a lone backslash at a stream window's end may grow before the
# stream drops it (:func:`outside_json_escapes`): twice a held value's 4 KiB bound.
LONE_BACKSLASH_HOLD = 8192
_ESCAPE_LETTERS = frozenset("nrtbfu")
# The character each one-letter escape stands for.
_ESCAPED = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f"}
# The escapes of a backslash and a slash, written after a backslash as themselves, which
# a decoded text reads as one character each (not the quote: read as a quote, ``\\"``
# would start or end a value where the text has none).
_ONE_CHARACTER = frozenset("\\/")
# How far after an escape's backslash the backslash of a ``\\`` or ``\/`` may lie for
# :func:`json_decoded` to read that pair as one character. A stream's look-behind holds
# 1024 characters before a pair it has not sent, so an escape this near still has the
# :data:`_BACKSLASHES_MAX` characters its backslash run is counted over in the window,
# and a stream reads it, and finds no nearer one, as the whole text does.
_PAIR_REACH = 1024 - 64
# The escapes of a line break, after the backslash (hex digits in either case).
_BREAK_ESCAPES = ("n", "r", "u000a", "u000d")


def json_escape_at(text: str, s: int) -> int:
    """How many characters from ``text[s]`` on a JSON string escape takes after its
    backslash: 1 for ``\\n``, ``\\r``, ``\\t``, ``\\b`` and ``\\f``, 5 for ``\\u`` and four
    hex digits, 0 when no escape starts at ``text[s - 1]``.

    An escape starts after an odd run of backslashes (a run of ``_BACKSLASHES_MAX`` or
    more counts as odd); ``\\\\n`` is an escaped backslash and the letter ``n``.
    """
    if not 0 < s < len(text) or not _odd_run(text, s - 1):
        return 0
    if text[s] in "nrtbf":
        return 1
    hex4 = text[s + 1 : s + 5]
    return 5 if text[s] == "u" and len(hex4) == 4 and all(c in _HEX for c in hex4) else 0


def json_char(text: str, j: int, anchor: int | None = None) -> tuple[str, int, int]:
    """``(character, end, anchor)`` of the backslash ``text[j]`` as :func:`json_decoded`
    reads it: the one place that decides whether an escape is read as one character,
    and so goes on with a value of that character (``stream.discard`` drops a base64 run
    on through one the same way). An escape (:func:`json_escape_at`) is the character it
    stands for, up to *end*, and becomes the *anchor*. An escaped backslash or slash whose
    backslash starts no escape is the character it stands for when that backslash lies at
    most :data:`_PAIR_REACH` after *anchor*, the backslash of the escape read last before
    it, and is read past (*end* after it, character ``""``) when it lies farther; a pair
    is never an anchor. Any other backslash, an escaped quote's too (a quoted value's reader
    reads that one: :func:`escaped_quote`), is ``("", j + 1, anchor)``. *anchor* None is
    the last escape in the :data:`_PAIR_REACH` before *j*, read back over *text* (a
    stream's drop, whose text before *j* is its look-behind)."""
    if anchor is None:
        lo = max(0, j - _PAIR_REACH)
        b = text.rfind("\\", lo, j)
        while b != -1 and not json_escape_at(text, b + 1):
            b = text.rfind("\\", lo, b)
        anchor = b if b != -1 else j - _PAIR_REACH - 1
    k = json_escape_at(text, j + 1)
    if k:
        end = j + 1 + k
        return (_ESCAPED[text[j + 1]] if k == 1 else chr(int(text[j + 2 : end], 16))), end, j
    if text[j + 1 : j + 2] in _ONE_CHARACTER and not json_escape_at(text, j + 2):
        return (text[j + 1] if j - anchor <= _PAIR_REACH else ""), j + 2, anchor
    return "", j + 1, anchor


def escaped_quote(text: str, i: int) -> bool:
    """Whether ``text[i:i + 2]`` is an escaped quote ``\\"``, its backslash ending an odd
    run as :func:`json_escape_at` counts one. A reader of a quoted value starts and ends
    that value at one as at a quote, the escape kept as written."""
    return text[i : i + 2] == '\\"' and _odd_run(text, i)


def _odd_run(text: str, b: int) -> bool:
    """Whether ``text[b]`` ends an odd run of backslashes, as :func:`json_escape_at`
    counts it."""
    j = b
    while j > b - _BACKSLASHES_MAX and j >= 0 and text[j] == "\\":
        j -= 1
    return (b - j) % 2 == 1


def open_json_escape(text: str, breaks: bool = False) -> int:
    """Where *text* ends in what may still become a JSON string escape whose letters
    have not arrived, its backslash: an odd run of backslashes, alone or then ``u`` and
    fewer than four hex digits; with *breaks*, only what may still become an escaped
    line break (a prefix of ``u000a`` or ``u000d`` after the run), the run counted whole
    as :func:`json_break` counts the one before a quote. ``len(text)`` when it ends in
    none."""
    b = text.rfind("\\", max(0, len(text) - 5))
    if b == -1:
        return len(text)
    rest = text[b + 1 :]
    if breaks:
        return b if "u000".startswith(rest) and not _even_run_before(text, b + 1) else len(text)
    may = rest[:1] in ("", "u") and all(c in _HEX for c in rest[1:])
    return b if may and _odd_run(text, b) else len(text)


def json_break(text: str, end: int) -> int:
    """The backslash of the first escaped line break (``\\n``, ``\\r``, ``\\u000a``,
    ``\\u000d``), or the first quote no backslash escapes (the end of a JSON string),
    that starts before *end*; *end* when none does."""
    quote = text.find('"', 0, end)
    while quote != -1 and not _even_run_before(text, quote):
        quote = text.find('"', quote + 1, end)
    if quote != -1:
        end = quote
    j = text.find("\\", 0, end)
    while j != -1:
        k = (
            json_escape_at(text, j + 1)
            if text[j + 1 : j + 2] in ("n", "r", "u") and not _even_run_before(text, j + 1)
            else 0
        )
        if k and text[j + 1 : j + 1 + k].lower() in _BREAK_ESCAPES:
            return j
        j = text.find("\\", j + 1 + k, end)
    return end


def starts_json_break(text: str, i: int) -> bool:
    """Whether ``text[i]`` is the backslash of an escaped line break or a quote no
    backslash escapes, as :func:`json_break` finds them, the backslash run before it
    counted whole: where a stream's drop of a value held on a JSON line ends."""
    if text[i : i + 1] not in ('"', "\\") or not _even_run_before(text, i):
        return False
    if text[i] == '"':
        return True
    k = json_escape_at(text, i + 1)
    return k > 0 and text[i + 1 : i + 1 + k].lower() in _BREAK_ESCAPES


def window_hits(hits: list[Hit], window: str, base: int) -> list[Hit]:
    """The hits of a read of *window* that are the window's text's own, where that text
    starts at *base*: each hit that starts there or later, and, when the text starts
    at a JSON break (:func:`starts_json_break`), as a JSON line drop's end
    does, the part from *base* on of each Secret hit that starts before it and ends
    after it. Such a hit is a value the whole text reads on from the dropped line
    through the escaped line break (``password=`` as written past ``\\n``), so the
    text after the drop is masked as the whole text masks it. A cut never falls inside
    a hit it read, so no other window starts inside one."""
    own = [h for h in hits if h.start >= base]
    if not 0 < base < len(window) or not starts_json_break(window, base):
        return own
    return own + [
        replace(h, start=base) for h in hits if h.tier == SECRET and h.start < base < h.end
    ]


def after_json_escape(text: str, i: int) -> bool:
    """Whether ``text[:i]`` ends in a JSON string escape (:func:`json_escape_at`), which
    reads as a break before ``text[i]``, not as a word glued to it."""
    return json_escape_at(text, i - 1) == 1 or json_escape_at(text, i - 5) == 5


def blank_json_escapes(text: str) -> str:
    """*text* with each JSON string escape (:func:`json_escape_at`) written as blanks,
    one index for one, its last as the line break or tab it stands for: readers of
    lines, words and unquoted values then read a JSON-encoded text as the text it holds.
    With an escape in it, an end that may still become one (:func:`open_json_escape`)
    is written as blanks too, so a value read there stops before it. *text* itself when
    it holds no escape."""
    return _json_views(text)[0]


def json_views(text: str, final: bool = True) -> list[str]:
    """The views of *text* a JSON-escape read reads, one index for one:
    :func:`blank_json_escapes`, then, where that differs, the same with each escape of a
    character that is not a space, tab or line break written as that character at each
    of its indexes (``\\u00e9`` as ``éééééé``), so a value reads on through it. A reader
    that counts a character (a quote pair, a run of ``*``) reads the first as the text it
    holds, one that reads through a letter of a value the second. Empty when *text*
    holds no escape. When not *final* (a stream window) and *text* ends in what may still become
    an escape (:func:`open_json_escape`), each view ends before it, so a value read up
    to there is held as at the window's end, not ended there; with no whole escape
    before it, the one view is *text* up to there."""
    at = len(text) if final else open_json_escape(text)
    blank, chars = _json_views(text)
    if blank is text:
        return [] if at == len(text) else [text[:at]]
    views = [blank] if chars is blank else [blank, chars]
    return views if at == len(text) else [view[:at] for view in views]


# The escaped blanks the views end a value at: the ones every reader as written stops at.
_ENDING_BLANKS = frozenset(" \t\r\n")


def _json_views(text: str) -> tuple[str, str]:
    """The two views of :func:`json_views`, from one scan; *text* itself for each that
    changes nothing."""
    blank: list[str] = []
    chars: list[str] = []
    same = True
    last = 0
    j = text.find("\\")
    while j != -1:
        k = json_escape_at(text, j + 1) if text[j + 1 : j + 2] in _ESCAPE_LETTERS else 0
        if k:
            end = j + 1 + k
            ch = _ESCAPED[text[j + 1]] if k == 1 else chr(int(text[j + 2 : end], 16))
            spaced = " " * k + (ch if ch in "\n\r\t" else " ")
            piece = text[last:j]
            blank += (piece, spaced)
            # A value reads on through a blank the readers as written read through
            # (``\u00a0``, ``\u3000``, ``\f``): only a space, tab or line break ends it.
            chars += (piece, spaced if ch in _ENDING_BLANKS else ch * (k + 1))
            same = same and ch in _ENDING_BLANKS
            last = end
        j = text.find("\\", j + 1 + k)
    if not blank:
        return text, text
    at = open_json_escape(text)
    rest = text[last:at] + " " * (len(text) - at)
    view = "".join(blank) + rest
    return view, view if same else "".join(chars) + rest


def outside_json_escapes(
    text: str, hits: list[Hit], opens: list[int], final: bool = True
) -> tuple[list[Hit], list[int]]:
    """*hits* and *opens* of a read of a :func:`json_views` view of *text*, none
    inside a JSON string escape: a hit that starts strictly inside one (after its
    backslash, before its end) takes the whole escape, one that ends inside an escape of
    a blank or line break ends at its backslash (the value ends before the break, which
    stays), one that ends inside any other escape takes it whole, and an open inside one
    moves back to its backslash, so no mask splits an escape. When not *final* and the views
    end before what may still become an escape, a held value (a hit with a tail) that
    runs to their end runs to the end of *text*, as it does when the window ends on a
    whole escape, so a stream drops it past its bound, not holds it. Before a lone
    backslash, which may also end the value (``\\"``), that waits until the value is
    longer than :data:`LONE_BACKSLASH_HOLD`, so the next window shows which it is, and the
    value is held open from its start, so a stream holds it at a display boundary too."""
    cut = len(text) if final else open_json_escape(text)
    lone = text[cut + 1 : cut + 2] != "u"
    whole: list[Hit] = []
    waits: list[int] = []
    for hit in hits:
        if hit.tail and hit.end == cut < len(text):
            if not lone or hit.end - hit.start > LONE_BACKSLASH_HOLD:
                hit = replace(hit, end=len(text))
            else:
                waits.append(hit.start)
        start, end = _escape_around(text, hit.start)[0], _end_outside(text, hit.end)
        if end <= start:
            end = _escape_around(text, hit.end)[1]
        whole.append(
            hit if (start, end) == (hit.start, hit.end) else replace(hit, start=start, end=end)
        )
    return whole, [_escape_around(text, at)[0] for at in opens + waits]


def json_string_lines(text: str, view: str) -> str:
    """*view*, a :func:`json_views` view of *text*, with the quote that ends each JSON
    string holding an escape written as a line break, one index for one: a line read
    from an escape on (after an escaped line break or tab) ends where its string ends,
    as a stream's drop of a value held on it does (``model.TAIL_JSON_LINE``), and a
    value on it never reads on into the text after the string. That break starts no
    line, though: a hit a read of this view starts after it, before the next escape or
    line break, is dropped (:func:`outside_string_ends`). A string ends at the first
    quote no backslash escapes; one that does not end in *view* runs on."""
    ends = _string_ends(text, len(view))
    if not ends:
        return view
    out = list(view)
    for at, _ in ends:
        out[at] = "\n"
    return "".join(out)


def outside_string_ends(
    text: str, size: int, hits: list[Hit], mid_line: Callable[[], set[int]]
) -> list[Hit]:
    """*hits* of a read of a :func:`json_string_lines` view of *text* (*size* long) but
    those that start after the quote that ends a JSON string holding an escape, before
    the next escape or line break, where the :func:`json_decoded` text of the last
    :func:`json_views` view, which keeps that quote as written, starts none
    (*mid_line*, where that read starts a hit, called only when a hit starts there):
    that view writes the quote as a line break so a value read from the escape stops
    there, but the text after it is on the line the quote is on, so a label there
    (``Loaded "C:\\new" password: ...``) is read where the text has it, in the middle
    of that line. A hit that read starts too needs no line start (a header value
    holding ``\\u002B``, read whole through the escape), and a hit that starts after
    the next escape (a ``-u`` after ``\\t``) stays."""
    ends = _string_ends(text, size) if hits else []
    if not ends:
        return hits
    quotes = [at for at, _ in ends]
    kept: list[Hit] = []
    for hit in hits:
        i = bisect_right(quotes, hit.start) - 1
        if i < 0 or hit.start >= ends[i][1] or hit.start in mid_line():
            kept.append(hit)
    return kept


def _string_ends(text: str, size: int) -> list[tuple[int, int]]:
    """Each quote before *size* that ends a JSON string of *text* holding an escape,
    with where the text after it on the same line runs to: the next escape outside a
    string, the next line break, or *size* (a lone carriage return starts no line for
    the labelled-secret reader, and the read as written reads a header after one).
    Linear: the stretches after the quotes do not overlap."""
    ends: list[list[int]] = []
    last = -1
    j = text.find("\\", 0, size)
    while j != -1:
        k = json_escape_at(text, j + 1) if text[j + 1 : j + 2] in _ESCAPE_LETTERS else 0
        if k and j > last:
            if ends and ends[-1][1] > j:
                ends[-1][1] = j
            last = _string_end(text, j + 1 + k)
            if last < size:
                ends.append([last, size])
        j = text.find("\\", j + 1 + k, size)
    for end in ends:
        found = text.find("\n", end[0] + 1, end[1])
        end[1] = end[1] if found == -1 else found
    return [(at, stop) for at, stop in ends]


def json_decoded(text: str, view: str) -> tuple[str, Callable[[int], int] | None]:
    """*view*, a :func:`json_views` view of *text* (or its :func:`json_string_lines`),
    with each escape it writes as that escape's character at each of its indexes read
    as the one character (the two escapes of a surrogate pair as the one character the
    pair encodes), each escape of a blank or line break as the one character *view*
    writes at its last index (the line break, carriage return or tab it stands for, or a
    space), each escaped backslash or slash whose backslash lies at most
    :data:`_PAIR_REACH` characters after the backslash of an escape read before it as
    the one character it stands for (but the backslash before a letter that ends a run
    of :data:`_BACKSLASHES_MAX` or more, which :func:`json_escape_at` reads as an
    escape, as *view* writes it), and the map of an index of the result back into
    *text*: a value read there is as long as, and spelled as, its decoded text
    (``\\u5df2`` and ``\\u00a0`` are one character each, not six, ``\\\\`` and ``\\/``
    in ``\\npassword: a\\\\b`` one, not two), and ends where *view* ends it. An
    escaped backslash or slash farther than that from every escape before it is two
    characters, as in a text that holds no escape, and neither a later escape nor an
    earlier pair makes it one, so a stream window, which holds that reach before a pair
    it has not sent, reads it as the whole text does. ``(view, None)`` when *view*
    holds no escape, or writes one of a character that is not a blank as blanks (the
    blank view of a text that holds one)."""
    out: list[str] = []
    marks: list[int] = []
    shifts: list[int] = []
    last = shift = 0
    # Where the last escape read starts, its backslash.
    anchor = -_PAIR_REACH - 1
    j = text.find("\\", 0, len(view))
    while j != -1:
        ch, end, at = json_char(text, j, anchor)
        if at == anchor:
            # No escape: a pair within reach of the escape before it, whole in *view*,
            # is the one character it stands for (:func:`json_char`).
            if ch and end <= len(view):
                out += (view[last:j], view[j + 1])
                shift += 1
                marks.append(end - shift)
                shifts.append(shift)
                last = end
            j = text.find("\\", end, len(view))
            continue
        k = end - j - 1
        if ch.isspace():
            ch = view[j + k]
        elif view[j] != ch:
            return view, None
        # A high surrogate's escape right before a low one's is the one character
        # the pair encodes (``\\ud83d\\udd12``), both escapes read back to it.
        elif "\ud800" <= ch < "\udc00" and j + 12 <= len(view):
            lo = int(text[j + 8 : j + 12], 16) if json_escape_at(text, j + 7) == 5 else 0
            if 0xDC00 <= lo < 0xE000:
                ch, k = chr(0x10000 + (ord(ch) - 0xD800) * 0x400 + lo - 0xDC00), 11
        out += (view[last:j], ch)
        shift += k
        marks.append(j + 1 + k - shift)
        shifts.append(shift)
        last = j + 1 + k
        anchor = j
        j = text.find("\\", j + 1 + k, len(view))
    if not marks:
        return view, None
    out.append(view[last:])

    def to_text(i: int) -> int:
        at = bisect_right(marks, i) - 1
        return i + (shifts[at] if at >= 0 else 0)

    return "".join(out), to_text


def decoded_reading(
    found: tuple[list[Hit], list[int]],
    decoded: tuple[list[Hit], list[int]],
    to_text: Callable[[int], int],
) -> tuple[list[Hit], list[int]]:
    """The hits and opens of a read of a view, *found*, with every hit it decided (one
    with no tail) taken instead from *decoded*, the same reader's hits and opens on the
    :func:`json_decoded` text of the views, read back into the text through *to_text*:
    a value is judged as its decoded text is, in each view. A held value (a hit with a
    tail) and an open stay as the view read them, so a stream holds or drops a value by
    the text it spans; a value the decoded read holds is taken too (a base64 run it
    reads on through ``\\/`` past the view's end of it, to the window's end), and a hit
    the view decided that ends at or after a value the decoded read still holds open, or
    holds, stays too, so a stream never lets one go undecided. The decoded read's opens
    are added once, after every view is read (:func:`decoded_opens`)."""
    hits, opens = found
    more, more_opens = decoded
    held = min(map(to_text, more_opens + [hit.start for hit in more if hit.tail]), default=None)
    return [hit for hit in hits if hit.tail or (held is not None and hit.end >= held)] + [
        replace(
            hit,
            start=to_text(hit.start),
            end=to_text(hit.end),
            anchor=to_text(hit.anchor) if hit.anchor >= 0 else -1,
        )
        for hit in more
    ], opens


def decoded_opens(
    text: str, hits: list[Hit], opens: list[int], to_text: Callable[[int], int]
) -> list[int]:
    """The opens of a reader's read of the :func:`json_decoded` text of *text*'s views,
    *opens*, read back into *text* through *to_text*, none inside an escape: a value the
    decoded text still holds open holds a stream though a view read decided it, as one
    whose escaped spelling is longer than its reader's bound is. *hits* are that
    reader's hits of every read of *text* merged; an open at or before the start of one
    with a tail is not added, since a held value runs on to the window's end and a
    stream drops it by the text it spans, past its bound, rather than holds it while
    its decoded text is shorter."""
    last = max((hit.start for hit in hits if hit.tail), default=-1)
    return [at for at in (_escape_around(text, to_text(o))[0] for o in opens) if at > last]


def _string_end(text: str, i: int) -> int:
    """The first quote at or after *i* that no backslash escapes (its run of
    backslashes counted whole); ``len(text)`` when none does."""
    quote = text.find('"', i)
    while quote != -1 and not _even_run_before(text, quote):
        quote = text.find('"', quote + 1)
    return len(text) if quote == -1 else quote


def _end_outside(text: str, i: int) -> int:
    """Where a hit that ends at *i* ends outside every JSON string escape: at the
    backslash of an escape of a blank or line break *i* falls strictly inside, at the end
    of any other one, and at the backslash of an escaped quote, backslash or slash it
    ends right after (``\\"``), so that escape stays whole too; *i* otherwise."""
    b, e = _escape_around(text, i)
    if (b, e) == (i, i):
        if 0 < i < len(text) and text[i] in '"\\/' and not _even_run_before(text, i):
            return i - 1
        return i
    ch = _ESCAPED[text[b + 1]] if e - b == 2 else chr(int(text[b + 2 : e], 16))
    return b if ch.isspace() else e


def _even_run_before(text: str, i: int) -> bool:
    """Whether the run of backslashes right before ``text[i]`` is even (none counts),
    counted whole: a quote after it ends a JSON string."""
    j = i - 1
    while j >= 0 and text[j] == "\\":
        j -= 1
    return (i - 1 - j) % 2 == 0


def _escape_around(text: str, i: int) -> tuple[int, int]:
    """``(start, end)`` of the JSON string escape *i* falls strictly inside, after its
    backslash and before its end; ``(i, i)`` when it falls in none."""
    b = text.rfind("\\", max(0, i - 5), i)
    k = json_escape_at(text, b + 1) if b != -1 else 0
    return (b, b + 1 + k) if b + 1 + k > i else (i, i)


class StopScanner:
    """``first_of`` for increasing start positions, reusing the stop-free stretch read.

    Anchors inside a run already read start from where that read ended, so each
    character is searched a bounded number of times however many anchors share a run.
    """

    def __init__(self, text: str, stops: str) -> None:
        self._text = text
        self._stops = stops
        self._lo = -1
        self._hi = -1
        self._stopped = False

    def end(self, start: int, limit: int) -> int:
        n = len(self._text)
        limit = min(limit, n)
        if self._lo <= start <= self._hi:
            if self._stopped or self._hi >= limit:
                return min(self._hi, limit)
            begin = self._hi
        else:
            self._lo = start
            begin = start
        found = first_of(self._text, begin, self._stops, limit)
        self._hi = found
        self._stopped = found < limit or found >= n
        return found


def first_of(text: str, start: int, stops: str, limit: int) -> int:
    """Index of the first character of ``stops`` in ``text[start:limit]``, else ``limit``."""
    limit = min(limit, len(text))
    best = limit
    for ch in stops:
        i = text.find(ch, start, best)
        if i != -1:
            best = i
    return best
