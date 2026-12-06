"""Text hygiene for data that may reach a model request payload.

Why this module exists
----------------------
The upstream CodeHalu benchmark carries invisible Unicode characters in its
text: zero-width spaces (U+200B) in problem statements, and right-to-left
marks (U+200F) inside the date comments of some model-written solutions.
Those characters are harmless to Python, but they are *not* harmless to an
agent conversation: the model backend rejects any request whose payload
contains bidirectional control characters with

    Bad Request -- Malformed bidi request payload

and once such a character has been read into the conversation, **every
subsequent turn of that chat fails**, because the payload is replayed each
time.

So the fix belongs in the data pipeline: strip these characters when
materialising a dataset, and refuse to let them back in.

What gets stripped
------------------
* The bidi controls: U+202A-U+202E (embeddings/overrides), U+2066-U+2069
  (isolates), U+200E/U+200F (LRM/RLM), U+061C (ALM).
* The invisible formatting characters: U+200B (ZWSP), U+200C/U+200D
  (ZWNJ/ZWJ), U+FEFF (BOM/ZWNBSP).
* C0/C1 control characters other than tab, newline and carriage return.

What is deliberately *not* stripped
----------------------------------
Ordinary non-ASCII text (Arabic digits, Greek letters, CJK, box drawing)
is legitimate content and must survive untouched.  Only characters that are
invisible or that reorder the display of surrounding text qualify.
"""
from __future__ import annotations

import unicodedata

# Bidirectional formatting: these reorder the rendering of the text around
# them, which is exactly what the backend refuses to accept.
BIDI_CONTROLS = frozenset(
    {
        0x061C,  # ARABIC LETTER MARK
        0x200E,  # LEFT-TO-RIGHT MARK
        0x200F,  # RIGHT-TO-LEFT MARK
        0x202A,  # LEFT-TO-RIGHT EMBEDDING
        0x202B,  # RIGHT-TO-LEFT EMBEDDING
        0x202C,  # POP DIRECTIONAL FORMATTING
        0x202D,  # LEFT-TO-RIGHT OVERRIDE
        0x202E,  # RIGHT-TO-LEFT OVERRIDE
        0x2066,  # LEFT-TO-RIGHT ISOLATE
        0x2067,  # RIGHT-TO-LEFT ISOLATE
        0x2068,  # FIRST STRONG ISOLATE
        0x2069,  # POP DIRECTIONAL ISOLATE
    }
)

# Invisible formatting characters: they carry no meaning in source code but
# they are still control characters in a JSON payload.
INVISIBLE_FORMATS = frozenset(
    {
        0x200B,  # ZERO WIDTH SPACE
        0x200C,  # ZERO WIDTH NON-JOINER
        0x200D,  # ZERO WIDTH JOINER
        0xFEFF,  # ZERO WIDTH NO-BREAK SPACE / BOM
    }
)

# The characters that are allowed to survive, because Python source and
# plain-text data legitimately contain them.
ALLOWED_CONTROLS = frozenset({0x09, 0x0A, 0x0D})


def _is_strippable(ch: str) -> bool:
    cp = ord(ch)
    if cp in BIDI_CONTROLS or cp in INVISIBLE_FORMATS:
        return True
    if cp in ALLOWED_CONTROLS:
        return False
    category = unicodedata.category(ch)
    if category == "Cc":  # C0 and C1 controls
        return True
    if category == "Cf":  # any other format character
        return True
    if category in ("Zl", "Zp"):  # line/paragraph separators
        return True
    return False


def strip_invisible(text: str) -> str:
    """Return ``text`` with every invisible or bidi control character removed.

    Ordinary non-ASCII characters (Arabic digits, Greek letters, CJK) are
    left untouched -- only characters that are invisible or that reorder
    the display of the text around them are removed.
    """
    if not text:
        return text
    if not any(_is_strippable(ch) for ch in text):
        return text
    return "".join(ch for ch in text if not _is_strippable(ch))


def find_invisible(text: str) -> list[tuple[int, str]]:
    """Return ``(codepoint, unicode_name)`` for each strippable character."""
    found: list[tuple[int, str]] = []
    for ch in text:
        if _is_strippable(ch):
            found.append((ord(ch), unicodedata.name(ch, "UNNAMED")))
    return found


def has_invisible(text: str) -> bool:
    """True when ``text`` contains at least one strippable character."""
    return any(_is_strippable(ch) for ch in text)


def clean_value(value):
    """Recursively strip invisible characters from strings inside ``value``.

    Works on the nested structure of a dataset record, so a single call can
    sanitise an entire sample.
    """
    if isinstance(value, str):
        return strip_invisible(value)
    if isinstance(value, list):
        return [clean_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(clean_value(item) for item in value)
    if isinstance(value, dict):
        return {key: clean_value(item) for key, item in value.items()}
    return value
