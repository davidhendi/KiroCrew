"""What the gate's scrub reads of one decision request, and the reading redactors share.

A string can itself be JSON text: a tool call's arguments are stored that way
(``acp/_dispatch_parts/session_update_parser.py``), and an argument can hold JSON text
again. JSON writes a newline as a backslash and a letter, and a letter right before a
key hides it from every pattern that starts at a word boundary. So a string is read as
it is and again with its escapes undone, one level at a time until none is left
(:func:`readings`). The escapes are undone as text, not by parsing: text a point cut
short does not parse and still holds them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from typing import Any

from kiro_crew.decisions.types import Question, question_texts

#: Between two strings the scan reads side by side. A pattern may run over a newline
#: (``Authorization: Bearer``, then the token), so without a character none matches,
#: one string's end and the next one's start could read as a key neither holds.
SCAN_BREAK = "\n\x00\n"

#: Levels of escaping :func:`readings` undoes before it gives up. Each level doubles the
#: backslashes of the one inside it, so text people write ends long before this; text
#: that does not is refused, never read in part.
MAX_LEVELS = 16


class UnreadDepthError(ValueError):
    """A string still held escapes after :data:`MAX_LEVELS` levels, so it is not cleared."""


def _inner(text: str) -> str:
    """*text* with one level of JSON's string escapes undone, for a scanner to read.

    Half of a surrogate pair is no character and breaks a scanner that encodes the text.
    It reads as U+FFFD, which no key holds; a whole pair reads as its character.
    """
    if "\\" not in text:
        return text
    # Imported here: a gate that never meets an escape does not load the memory module.
    from kiro_crew.memory_v2 import decode_json_escapes

    inner = decode_json_escapes(text)
    if inner == text:
        return text
    return inner.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def readings(text: str) -> Iterator[str]:
    """*text* with its escapes undone once, twice and so on, until none is left.

    Raises :class:`UnreadDepthError` past :data:`MAX_LEVELS`.
    """
    for _level in range(MAX_LEVELS):
        inner = _inner(text)
        if inner == text:
            return
        yield inner
        text = inner
    if _inner(text) != text:
        raise UnreadDepthError("escaped deeper than the scan reads")


def redact_readings(text: str, redact: Callable[[str], str]) -> str:
    """*text* after *redact*, applied to it and to each of its :func:`readings`.

    A key only a deeper reading shows cannot be cut out of the text as written, so the
    result is then that reading, with the key replaced. Otherwise it is ``redact(text)``.
    Run it on the whole text, before any clip. Raises what *redact* raises, and
    :class:`UnreadDepthError`: the caller drops the text on either.
    """
    result = current = redact(text)
    for _level in range(MAX_LEVELS + 1):
        inner = _inner(current)
        if inner == current:
            return result
        current = redact(inner)
        if current != inner:
            result = current
    raise UnreadDepthError("escaped deeper than the scan reads")


def _rendered(value: Any, strings: list[str]) -> str:
    """*value* laid out as JSON with every string as the provider decodes it.

    A key name stands beside its value, as it does on the wire. Each string, key names
    included, is also added to *strings*.
    """
    if isinstance(value, Mapping):
        items = (
            f"{_rendered(str(key), strings)}: {_rendered(item, strings)}"
            for key, item in value.items()
        )
        return "{" + ", ".join(items) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_rendered(item, strings) for item in value) + "]"
    if value is None or isinstance(value, (bool, int, float)):
        return str(value)
    text = value if isinstance(value, str) else str(value)
    strings.append(text)
    return f'"{text}"'


def scan_texts(
    state: dict | str, questions: list[Question], model: str = "", unclipped: str = ""
) -> Iterator[str]:
    """Everything the scrub must clear, as texts to scan one by one.

    The questions and the provider model id are scanned alongside the state
    because they leave the machine in the same request: "the state was clean" says
    nothing about the rubric sent with it, and ``provider.model`` comes from the
    agent-writable config. *unclipped* is what a point cut to build the state.

    The first text is all of it as the provider reads it. Each one after it holds the
    strings that still had escapes, undone one level more. They are separate texts
    because the scanner's decode allowance (``redaction_structured.encoded``) is spent
    per text: one long encoded run read at two levels in one text would use it twice.
    """
    strings: list[str] = []
    if isinstance(state, str):
        strings.append(state)
        parts = [state]
    else:
        parts = [_rendered(state, strings)]
    beside = [model]
    for question in questions:
        beside.extend(question_texts(question))
    beside.append(unclipped)
    yield SCAN_BREAK.join(parts + beside)
    waiting = [readings(text) for text in strings + beside if "\\" in text]
    while waiting:
        level = [
            (text, reading) for reading in waiting if (text := next(reading, None)) is not None
        ]
        if not level:
            return
        yield SCAN_BREAK.join(text for text, _reading in level)
        waiting = [reading for _text, reading in level]
