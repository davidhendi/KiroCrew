"""The words of an ask, and how well each one matches a session's text, in any script.

``sessions_find`` compares the words the person remembers with a title, a folder, a tag
and a summary. A script written with spaces gives its words itself. The others are read
as the session search reads them, never by a splitter of this module's own: the text is
folded by ``search_fold.fold_text``, cut into scripts by ``cjk_script.script_runs``, and a
run of Han characters is split by the gateway's dictionary
(``history_search._cjk_words``). Where no dictionary answers (kana, Thai, a host
without it) a run is compared by its overlapping character pairs, the evidence that
search ranks such a run by.

A word of an unspaced script is looked for INSIDE the text, since the text has no word
borders to compare with. One shared character is never a match for a longer word.

One function, :func:`_runs`, splits the ask and every text it is compared with. A letter
keeps its combining marks and joiners there, so a script that needs them (Devanagari,
Bengali, Tamil, Arabic, Khmer) gives whole words on both sides.

A term written with a sign in it (``R&D``, ``1.2.3``, ``C++``, ``node.js``) is one word, matched
as it is written: its letters apart are not it.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import groupby
from typing import Final

from kiro_crew.cjk_script import is_cjk_char, is_kana_char, script_runs
from kiro_crew.search_fold import fold_text, is_mark, letter_start

_EXACT: Final = 1.0
_STEM: Final = 0.9
_PREFIX: Final = 0.8
_NEAR: Final = 0.6
_NEAR_RATIO: Final = 0.8
_PREFIX_MIN_CHARS: Final = 3
#: What a text must hold of a long unspaced word's pieces: this part, and two of them, so
#: ``로그`` (a log) is no match for ``로그인`` (a sign-in).
_PIECES_MIN: Final = 0.5
_PIECES_MIN_COUNT: Final = 2
#: A lone character of a longer ask is weak evidence, as in the session search.
LIGHT_WEIGHT: Final = 0.25

_SUFFIXES: Final = ("ing", "ed", "s")
_STEM_MIN_CHARS: Final = 3

LATIN: Final = "latin"  # any script with word spaces, Hangul aside
HAN: Final = "han"  # Chinese and Japanese
HANGUL: Final = "hangul"
SIGNED: Final = "signed"  # letters or digits with a sign in them, such as R&D
THAI: Final = "thai"  # Thai, Lao, Burmese, Khmer: no spaces, marks inside words
#: How many characters one piece of a run has, by script.
_PIECE_CHARS: Final = {HAN: 2, HANGUL: 2, THAI: 3}

#: The signs that make a term of the letters around them, and those that only end one.
_SIGNS: Final = frozenset("&./+#_-@:~$%*=|\\")
_END_SIGNS: Final = "+#"
#: What names a pull or merge request before its number: a chat may write only the number.
_REFERENCE_WORDS: Final = frozenset({"pr", "mr"})
#: A signed term with a part this long is also found with its signs left out or spaced.
_SIGNED_PART_CHARS: Final = 3
#: A plain word this short is looked for as a whole word in a chat too.
_SHORT_CHARS: Final = 2

#: Words an ask about a session carries that name no session.
_STOP_WORDS: Final = frozenset(
    {
        "a", "about", "an", "and", "any", "at", "can", "chat", "did", "doing",
        "find", "for", "from", "go", "i", "in", "is", "it", "me", "my", "of",
        "on", "one", "open", "or", "remember", "session", "sessions", "show",
        "take", "that", "the", "this", "to", "was", "were", "where", "which",
        "with", "working",
        # Chinese, simplified and traditional.
        "的", "了", "在", "是", "我", "我的", "把", "给", "給", "去", "到", "带", "帶", "和",
        "跟", "与", "與", "吗", "嗎", "呢", "吧", "里", "裡", "请", "請", "帮", "幫", "帮我",
        "幫我", "那", "那个", "那個", "这", "這", "这个", "這個", "哪个", "哪個", "一个", "一個",
        "找", "找到", "带我去", "帶我去", "打开", "打開", "关于", "關於", "有关", "有關", "正在", "会话", "會話",
        "聊天", "对话", "對話",
        # Japanese.
        "あの", "その", "この", "どの", "セッション", "チャット", "会話", "していた", "している",
        "してた", "してる", "について", "に関する", "開いて", "見せて", "探して", "ください",
        # Korean, without its particles.
        "그", "저", "이", "내", "나의", "세션", "채팅", "대화", "있는", "있던", "하는", "하던",
        "했던", "찾아", "찾아줘", "열어", "열어줘", "보여줘", "관한", "대한", "관련",
        # Thai.
        "เซสชัน", "แชท", "ที่", "นั้น", "นี้", "กำลัง", "เกี่ยวกับ", "ของฉัน",
    }
)  # fmt: skip
#: The ones cut out of a run no dictionary split, longest first.
_STOP_PHRASES: Final = tuple(
    sorted((w for w in _STOP_WORDS if len(w) > 1 and not w.isascii()), key=len, reverse=True)
)
#: The single characters among them, cut from the ends of such a run.
_STOP_CHARS: Final = "".join(w for w in _STOP_WORDS if len(w) == 1 and not w.isascii())
#: What a Japanese word is followed by, and a Korean one carries at its end.
_KANA_PARTICLES: Final = "をのはがにでともへ"
_HANGUL_PARTICLES: Final = (
    "으로", "에서", "에게", "까지", "부터", "을", "를", "이", "가", "은", "는", "의", "에",
    "로", "와", "과", "도", "만",
)  # fmt: skip
_HANGUL_STEM_MIN_CHARS: Final = 2


@dataclass(frozen=True)
class Word:
    """One word of an ask, folded."""

    text: str
    script: str = LATIN
    #: A lone character, or a run of hiragana only: it adds a little, and an ask is matched
    #: whole without it.
    light: bool = False


@dataclass(frozen=True)
class Match:
    """How well a text holds an ask's words: 0 to their number, the parts of the text
    that matched (as written, in its order), and whether every word that matters did."""

    value: float = 0.0
    shown: tuple[str, ...] = ()
    whole: bool = False


def stem(word: str) -> str:
    """*word* less one common English ending, kept at :data:`_STEM_MIN_CHARS` or more."""
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= _STEM_MIN_CHARS:
            return word[: -len(suffix)]
    return word


def _bare_hangul(word: str) -> str:
    """*word* less one Korean particle, kept at two syllables or more."""
    for particle in _HANGUL_PARTICLES:
        if word.endswith(particle) and len(word) - len(particle) >= _HANGUL_STEM_MIN_CHARS:
            return word[: -len(particle)]
    return word


# ── the scripts of a text ──


def _is_hiragana(ch: str) -> bool:
    return "ぁ" <= ch <= "ゟ"


def _han(_ch: str) -> str:
    return HAN


def _script_of(ch: str) -> str:
    """The script of *ch* outside the CJK set."""
    cp = ord(ch)
    if 0xAC00 <= cp <= 0xD7A3:
        return HANGUL
    if 0x0E00 <= cp <= 0x0EFF or 0x1000 <= cp <= 0x109F or 0x1780 <= cp <= 0x17FF:
        return THAI
    return LATIN


def _in_word(ch: str) -> bool:
    return ch.isalnum() or is_mark(ch)


def _letters(word: str) -> int:
    """How many letters *word* has, its marks and joiners aside."""
    return sum(not is_mark(ch) for ch in word)


def _runs(folded: str) -> Iterator[tuple[int, str, str]]:
    """``(start, run, script)`` of each letter-and-digit run of *folded*, one script each."""
    at = 0
    for is_word, group in groupby(folded, key=_in_word):
        text = "".join(group)
        if is_word:
            start = at
            # The iteration mark stands for the Han character before it.
            for chunk, is_cjk in script_runs(text.replace("々", "一")):
                for script, same in groupby(chunk, key=_han if is_cjk else _script_of):
                    size = len(list(same))
                    run = text[start - at : start - at + size]
                    # A mark with no letter of this run before it is an emoji's.
                    lead = next((i for i, ch in enumerate(run) if not is_mark(ch)), size)
                    if lead < size:
                        yield start + lead, run[lead:], script
                    start += size
        at += len(text)


# ── the words of an ask ──


def ask_words(query: str) -> list[Word]:
    """BLOCKING on the first Chinese ask (it loads the dictionary). The words of *query*
    that can name a session, in order, without repeats."""
    words: dict[str, Word] = {}
    before = ""
    for term, script in _terms(fold_text(query)):
        for word in [Word(term, SIGNED)] if script == SIGNED else _words_of(term, script):
            if _is_reference(before, word.text):
                word = Word(word.text)  # a number is never a lone character there
            if word.text not in _STOP_WORDS:
                words.setdefault(word.text, word)
            before = word.text
    return list(words.values())


def _terms(folded: str) -> Iterator[tuple[str, str]]:
    """The runs of *folded*, those that only signs stand between joined as one term."""
    runs = list(_runs(folded))
    at = 0
    while at < len(runs):
        start, run, script = runs[at]
        end = start + len(run)
        at += 1
        if script != LATIN:
            yield run, script
            continue
        first = at
        while at < len(runs) and runs[at][2] == LATIN and runs[at][0] > end:
            if not _SIGNS.issuperset(folded[end : runs[at][0]]):
                break
            end = runs[at][0] + len(runs[at][1])
            at += 1
        if at == first + 1 and _is_reference(run, runs[first][1]):  # a sign between them
            yield run, LATIN
            yield runs[first][1], LATIN
            continue
        while end < len(folded) and folded[end] in _END_SIGNS:
            end += 1
        term = folded[start:end]
        yield term, LATIN if term == run else SIGNED


def _words_of(run: str, script: str) -> Iterable[Word]:
    if script == LATIN:
        return [Word(run, light=_letters(run) == 1)]
    if script == HANGUL:
        bare = _bare_hangul(run)
        return [] if bare in _STOP_WORDS else [Word(run, HANGUL)]
    if script == THAI:
        return [Word(piece, THAI) for piece in _without_phrases(run)]
    return [_han_word(piece) for piece in _han_pieces(run)]


def _han_word(piece: str) -> Word:
    return Word(piece, HAN, light=len(piece) == 1 or all(map(_is_hiragana, piece)))


def _without_phrases(run: str) -> list[str]:
    for phrase in _STOP_PHRASES:
        run = run.replace(phrase, " ")
    return run.split()


def _han_pieces(run: str) -> Iterator[str]:
    """The dictionary's words of a Han run, or what stands between the framing words of a
    run it does not split."""
    if any(map(is_kana_char, run)):
        for piece in _without_phrases(run):
            yield from _kana_pieces(piece)
        return
    from kiro_crew.history_search import CJK_SEGMENT_MAX_RUN_CHARS, _cjk_words

    size = CJK_SEGMENT_MAX_RUN_CHARS
    parts = [run[i : i + size] for i in range(0, len(run), size)]
    split = _cjk_words(parts)
    for part in parts:
        if part not in split:
            yield from filter(None, (p.strip(_STOP_CHARS) for p in _without_phrases(part)))
            continue
        # Neighbouring single characters are a word the dictionary lacks.
        for alone, same in groupby(split[part], key=lambda w: len(w) == 1 and w not in _STOP_WORDS):
            yield from _without_phrases("".join(same)) if alone else same


def _kana_pieces(piece: str) -> Iterator[str]:
    """A Japanese run cut where hiragana ends, each part less the particle it ends in."""
    start = 0
    for at in range(1, len(piece) + 1):
        if at == len(piece) or (_is_hiragana(piece[at - 1]) and not _is_hiragana(piece[at])):
            part = piece[start:at]
            start = at
            yield part.rstrip(_KANA_PARTICLES) or part


# ── the match ──


#: The answer for each pair of words one find has compared: sessions share most of theirs.
Seen = dict[tuple[str, str], float]


def match_text(words: list[Word], text: str, seen: Seen | None = None) -> Match:
    """How well *text* holds *words*. *seen* is kept between the texts of one find."""
    seen = {} if seen is None else seen
    folded = fold_text(text)
    # A fold that keeps the length keeps every position, so the text's own letters show.
    written = text if len(folded) == len(text) else folded
    spaced = [(start, run) for start, run, script in _runs(folded) if script == LATIN]
    total = 0.0
    spans: dict[str, tuple[int, int]] = {}
    missing = False
    heavy = [w for w in words if not w.light]
    for word in words:
        value, start, end = (
            _spaced_match(word.text, spaced, seen)
            if word.script == LATIN
            else (
                _signed_match(word.text, folded, spaced)
                if word.script == SIGNED
                else _inside_match(word, folded)
            )
        )
        if value:
            total += value * (LIGHT_WEIGHT if word.light else 1.0)
            spans.setdefault(folded[start:end], (start, end))
        if value < _NEAR and (not word.light or not heavy):
            missing = True
    shown = tuple(written[start:end] for start, end in sorted(spans.values()))
    return Match(total, shown, bool(total) and not missing)


def _spaced_match(token: str, runs: list[tuple[int, str]], seen: Seen) -> tuple[float, int, int]:
    best, at, size = 0.0, 0, 0
    for start, run in runs:
        value = seen.get((token, run))
        if value is None:
            value = seen[(token, run)] = _word_match(token, run)
        if value > best:
            best, at, size = value, start, len(run)
    return best, at, at + size


def _word_match(token: str, word: str) -> float:
    if word == token:
        return _EXACT
    if stem(word) == stem(token):
        return _STEM
    if _letters(token) >= _PREFIX_MIN_CHARS and word.startswith(token):
        return _PREFIX
    return _NEAR if _is_near(token, word) else 0.0


def _is_near(token: str, word: str) -> bool:
    """Whether two words of four letters or more are spelled nearly alike. The full
    comparison is slow, so the lengths and then the letters rule out most pairs first."""
    short, both = min(len(token), len(word)), len(token) + len(word)
    if short < 4 or 2 * short < _NEAR_RATIO * both:
        return False
    matcher = difflib.SequenceMatcher(None, token, word)
    return matcher.quick_ratio() >= _NEAR_RATIO and matcher.ratio() >= _NEAR_RATIO


def _signed_match(term: str, text: str, runs: list[tuple[int, str]]) -> tuple[float, int, int]:
    """*term* as it is written, else its parts next to each other in *text*."""
    at = find_whole(term, text)
    if at >= 0:
        return _EXACT, at, at + len(term)
    parts = _spaced_parts(term)
    for i in range(len(runs) - len(parts) + 1 if parts else 0):
        if [run for _start, run in runs[i : i + len(parts)]] == parts:
            last, run = runs[i + len(parts) - 1]
            return _STEM, runs[i][0], last + len(run)
    return 0.0, 0, 0


def _spaced_parts(term: str) -> list[str]:
    """The words of a signed term that is still itself without its signs (``sign-in``), or
    none for one that is not (``R&D``, ``1.2.3``)."""
    parts = [run for _start, run, _script in _runs(term)]
    return parts if any(_letters(part) >= _SIGNED_PART_CHARS for part in parts) else []


def find_whole(term: str, text: str) -> int:
    """Where folded *text* holds *term* with no letter or digit running on at its ends, or -1."""
    at = text.find(term)
    while at >= 0:
        end = at + len(term)
        # The letter before is what counts, not its last mark: an emoji ends in one too.
        before = at == 0 or not (term[0].isalnum() and _runs_on(text[letter_start(text, at - 1)]))
        if before and (end == len(text) or not (term[-1].isalnum() and _runs_on(text[end]))):
            return at
        at = text.find(term, at + 1)
    return -1


def _runs_on(ch: str) -> bool:
    return is_mark(ch) or (
        ch.isalnum() and ch != "々" and not is_cjk_char(ch) and _script_of(ch) == LATIN
    )


def _inside_match(word: Word, text: str) -> tuple[float, int, int]:
    """``(value, start, end)`` of *word* inside *text*, whole or by its pieces."""
    token = _bare_hangul(word.text) if word.script == HANGUL else word.text
    at = text.find(token)
    if at >= 0:
        value = _EXACT if word.script != HANGUL else _hangul_value(token, text)
        return value, at, at + len(token)
    size = _PIECE_CHARS[word.script]
    pieces = {token[i : i + size] for i in range(len(token) - size + 1)}
    count = sum(piece in text for piece in pieces)
    if count < _PIECES_MIN_COUNT or count < _PIECES_MIN * len(pieces):
        return 0.0, 0, 0
    longest = difflib.SequenceMatcher(None, text, token, autojunk=False).find_longest_match()
    return _STEM * count / len(pieces), longest.a, longest.a + longest.size


def _hangul_value(token: str, text: str) -> float:
    """Korean has word spaces: the word itself counts for more than a part of a longer one."""
    words = [run for _start, run, script in _runs(text) if script == HANGUL]
    if any(_bare_hangul(run) == token or run == token for run in words):
        return _EXACT
    return _STEM if any(run.startswith(token) for run in words) else _PREFIX


# ── what the chats are searched for ──

#: A run no dictionary split may hold more than the word a chat has, so its two ends of
#: this many characters are searched too, and while nothing matched, up to
#: :data:`_INNER_PARTS` parts between them.
_END_CHARS: Final = {HAN: 4, THAI: 8}
_INNER_PARTS: Final = 6


@dataclass(frozen=True)
class Search:
    """One query for the chats, and the terms a chat it finds must hold as whole words: the
    session search looks inside words, where ``v2`` is also in ``v20``."""

    query: str
    whole: tuple[str, ...] = ()
    #: Worth asking for while something else matched already.
    telling: bool = True
    #: The word of the ask it is, or is a part of.
    word: str = ""


def _search_text(word: Word) -> str:
    """*word* as the session search is asked for it: less an ending a chat may not have,
    and a signed term as one phrase."""
    if word.script == HANGUL:
        return _bare_hangul(word.text)
    if word.script == SIGNED:
        return f'"{word.text}"'
    return stem(word.text) if word.script == LATIN else word.text


def _must_be_whole(word: Word) -> bool:
    return word.script == SIGNED or (word.script == LATIN and _letters(word.text) <= _SHORT_CHARS)


def _is_reference(name: str, number: str) -> bool:
    """Whether the two words are a pull or merge request (``PR`` and a number): the session search
    then looks for every way to write it, each as a whole."""
    return name in _REFERENCE_WORDS and number.isdigit()


def _requests(words: list[Word]) -> dict[int, str]:
    """The requests among *words*, each by the place of its two words."""
    out: dict[int, str] = {}
    for i, (name, number) in enumerate(zip(words, words[1:])):
        if _is_reference(name.text, number.text):
            out[i] = out[i + 1] = f"{name.text} {number.text}"
    return out


def _parts(text: str, size: int) -> Iterator[tuple[str, bool]]:
    """*text*, its two ends of *size* characters, and what stands between those; and
    whether each is telling."""
    yield from ((part, True) for part in (text, text[-size:], text[:size]))
    step = max(1, size // 2)
    inner = range(step, len(text) - size, step)
    yield from ((text[at : at + size], False) for at in inner[:_INNER_PARTS])


def searches(words: list[Word]) -> tuple[Search | None, list[Search]]:
    """The one query for every word that matters, and the queries to ask one at a time, the
    most telling first. A lone character is in neither: every chat holds it."""
    named = [w for w in words if not (w.light and _letters(w.text) == 1)]
    ask = [w for w in named if not w.light] or named
    if not ask:
        return None, []
    requests = _requests(ask)
    whole = tuple(w.text for i, w in enumerate(ask) if i not in requests and _must_be_whole(w))
    out: dict[str, tuple[int, Search]] = {}
    requests = _requests(named)
    for i, word in enumerate(named):
        text = _search_text(word)
        if request := requests.get(i):
            out.setdefault(request, (2 * len(request), Search(request, word=request)))
            continue
        if _must_be_whole(word):
            size = 2 * len(word.text)
            out.setdefault(text, (size, Search(text, (word.text,), word=text)))
            if parts := _spaced_parts(word.text) if word.script == SIGNED else []:
                spaced = f'"{" ".join(parts)}"'
                out.setdefault(spaced, (size - 1, Search(spaced, word=text)))
            continue
        for part, telling in _parts(text, _END_CHARS.get(word.script, len(text))):
            # A character of an unspaced script says about as much as two letters.
            size = len(part) * (1 if word.script == LATIN else 2)
            telling = telling and size >= 4 and not word.light
            out.setdefault(part, (size, Search(part, telling=telling, word=text)))
    alone = sorted(out.values(), key=lambda item: (not item[1].telling, -item[0]))
    return Search(" ".join(map(_search_text, ask)), whole), [search for _size, search in alone]


def holds_phrase(words: list[Word], text: str) -> bool:
    """Whether *text* holds the ask's words side by side, in their order."""
    if len(words) < 2:
        return False
    folded = fold_text(text)
    if any(word.script == SIGNED for word in words):
        return " ".join(w.text for w in words) in " ".join(folded.split())
    runs = [run for _start, run, _script in _runs(folded)]
    if all(word.script == LATIN for word in words):
        return " ".join(w.text for w in words) in " ".join(runs)
    return "".join(w.text for w in words) in "".join(runs)


__all__ = [
    "Match",
    "Search",
    "Seen",
    "Word",
    "ask_words",
    "find_whole",
    "holds_phrase",
    "match_text",
    "searches",
    "stem",
]
