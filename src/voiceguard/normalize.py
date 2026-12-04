"""Text normalisation for ASR transcripts.

Speech-to-text output is noisy and adversarial content hides in it:
  * numbers come out as words ("four five three two", "double five", "oh")
  * digits get split by spaces / dashes / dots ("4532-0151 1283 0366")
  * words get spelled out ("g u a r a n t e e d")
All detectors work on the canonical form produced here, so one fix here
closes the gap for every policy.
"""
from __future__ import annotations

import re

_WORD_DIGITS = {
    "zero": "0", "oh": "0", "o": "0", "nil": "0",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
_REPEAT = {"double": 2, "triple": 3}
_SEPARATORS = {"-", ".", "/", ",", "dash", "hyphen", "space"}

_TOKEN_RE = re.compile(r"[a-z]+|\d+|[-./,]")
_SPACED_LETTERS_RE = re.compile(r"\b(?:[a-z] ){2,}[a-z]\b")
_NON_WORD_RE = re.compile(r"[^a-z0-9 ]+")
_WS_RE = re.compile(r"\s+")


def _join_spaced_letters(text: str) -> str:
    return _SPACED_LETTERS_RE.sub(lambda m: m.group(0).replace(" ", ""), text)


def canonical(text: str) -> str:
    """Lower-case, strip punctuation, collapse spelled-out words and whitespace."""
    t = text.lower()
    t = _NON_WORD_RE.sub(" ", t)
    t = _WS_RE.sub(" ", t).strip()
    t = _join_spaced_letters(t)
    return t


def digit_runs(text: str, min_len: int = 4) -> list[str]:
    """Return maximal digit sequences, merging spoken digits and separators.

    "my card is four five three two - 0151 1283 0366 4472" -> ["4532015112830366..."]
    A run is broken by any token that is not a digit, a digit word, a repeat
    word ("double"/"triple") or a separator.
    """
    tokens = _TOKEN_RE.findall(text.lower())
    runs: list[str] = []
    cur: list[str] = []
    pending_repeat = 1
    for tok in tokens:
        if tok.isdigit():
            # "double 5" -> "55"; the repeat applies to the first digit only
            cur.append(tok[0] * pending_repeat + tok[1:])
            pending_repeat = 1
        elif tok in _WORD_DIGITS and (tok != "o" or cur):
            # bare "o" only counts as zero when already inside a number
            cur.append(_WORD_DIGITS[tok] * pending_repeat)
            pending_repeat = 1
        elif tok in _REPEAT:
            pending_repeat = _REPEAT[tok]
        elif tok in _SEPARATORS and cur:
            continue
        else:
            if cur:
                runs.append("".join(cur))
            cur, pending_repeat = [], 1
    if cur:
        runs.append("".join(cur))
    return [r for r in runs if len(r) >= min_len]


def redact(text: str, max_len: int = 160) -> str:
    """Mask every digit except the last 4 of each digit cluster; trim length.

    Evidence stored in audit results must never re-leak the PII it reports.
    """
    def _mask(m: re.Match[str]) -> str:
        s = m.group(0)
        digits = [c for c in s if c.isdigit()]
        keep = 4 if len(digits) > 6 else 0
        out, seen = [], 0
        for c in s:
            if c.isdigit():
                seen += 1
                out.append(c if seen > len(digits) - keep else "X")
            else:
                out.append(c)
        return "".join(out)

    spoken = r"\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|double|triple)\b"
    masked = re.sub(spoken, "#", text, flags=re.IGNORECASE)
    masked = re.sub(r"\d[\d \-.]{2,}\d", _mask, masked)
    masked = re.sub(r"\b\d{1,3}\b", "X", masked)  # short numbers (CVV, OTP)
    out = masked
    return out if len(out) <= max_len else out[: max_len - 3] + "..."
