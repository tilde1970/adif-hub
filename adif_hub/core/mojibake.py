"""Repair UTF-8 text that was read as Windows-1252 ("STÃ‰PHANE" → "STÉPHANE").

Works on single sequences, so it also repairs values that are only partly
broken or were cut off, and repeats for multiply encoded text.  Characters
that are already lost (truncated sequences) stay as they are.
"""

from __future__ import annotations

import re

# byte → the character a Windows-1252 reader shows for it; the five bytes
# cp1252 leaves undefined come through as their Latin-1 control characters.
_CHARS = {b: bytes([b]).decode("cp1252", errors="ignore") or chr(b)
          for b in range(0x80, 0x100)}
_BYTES = {c: b for b, c in _CHARS.items()}
_BYTES.update({chr(b): b for b in range(0x80, 0xC0)})   # plain Latin-1 reader


def _class(first: int, last: int) -> str:
    return "[" + "".join(re.escape(_CHARS[b]) for b in range(first, last + 1)) + "]"


_CONT = "[" + "".join(re.escape(c) for c, b in _BYTES.items() if b < 0xC0) + "]"
# Only lead bytes that yield Latin, Greek, Cyrillic or punctuation.  C6 and CB
# cover ƒ, ˆ and ˜, which appear while unwinding multiply encoded text.
_SEQUENCE = re.compile(
    f"(?:{_class(0xC2, 0xC6)}|{_class(0xCB, 0xCB)}|{_class(0xCE, 0xD1)}){_CONT}"
    f"|{_class(0xE2, 0xE2)}{_CONT}{{2}}")


def _plausible(code: int) -> bool:
    return (0x00A0 <= code <= 0x024F       # Latin
            or 0x0370 <= code <= 0x04FF    # Greek, Cyrillic
            or 0x2010 <= code <= 0x20AC)   # punctuation, Euro


def _decode(match: re.Match) -> str:
    seq = match.group(0)
    try:
        char = bytes(_BYTES[c] if c in _BYTES else ord(c) for c in seq).decode("utf-8")
    except (UnicodeDecodeError, ValueError):
        return seq
    # Any Windows-1252 character can be an intermediate step of multiply
    # encoded text (ƒ, ˜, ™, …) and is repaired by the next pass.
    return char if _plausible(ord(char)) or char in _BYTES else seq


def repair(text: str) -> str:
    """Return *text* with mis-decoded UTF-8 sequences restored."""
    if text.isascii():
        return text
    for _ in range(4):
        fixed = _SEQUENCE.sub(_decode, text)
        if fixed == text:
            break
        text = fixed
    return text
