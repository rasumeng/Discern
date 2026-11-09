"""
Parser compatibility layer between the WEBP USFM sources and usfm-grammar v3.

The original files in data/webp_usfm/ are never modified. All
transformations happen on the in-memory copy and are reported to the
caller so the import log can record exactly what was normalized.

Transform #1 - nested wordlist inside poetic text blocks
-------------------------------------------------------
Some WEBP poetic lines wrap words in the nested wordlist marker that the
USFM 3.0 spec defines for footnote commentaries:

    \\qs \\+w Selah|strong="H5542"\\+w*.\\qs*

usfm-grammar's grammar disallows nested markers (\\+w*) inside character
markers (\\qs), and rejects the line. "Selah" is Scripture text, so the
transform unwraps the nested marker and its strong-number attribute,
keeping only the visible word:

    \\qs Selah.\\qs*

Outside \\qs blocks, identical \\+w usage inside \\wj (words of Jesus) and
inside footnotes parses cleanly, so only \\qs...\\qs* blocks are rewritten.
"""

import re

# Wordlist construct inside \\qs: '\+w word|strong="..." \+w*' -> 'word'
_PATTERN_QS_BLOCK = re.compile(r"\\qs\b.*?\\qs\*", re.S)
_PATTERN_NESTED_WORDLIST = re.compile(
    r"\\\+w[0-9]*\s+([^\\]*?)(\|strong=\"[^\"]*\")?\\\+w[0-9]*\*")


def normalize_for_parser(usfm_text):
    """Return (normalized_text, changes) where changes describes edits.

    The first tuple element is safe to hand to USFMParser; the second is a
    list of strings for the import log. The input string is not modified.
    """
    changes = []

    def unwrap(match):
        block = match.group(0)
        unwrapped, nested = _PATTERN_NESTED_WORDLIST.subn(r"\1", block)
        if nested:
            changes.append((
                "qs_wordlist_unwrap",
                f"unwrapped {nested} nested \\+w wordlist marker(s) "
                f"inside \\qs block: {block[:60]!r}",
            ))
        return unwrapped

    normalized = _PATTERN_QS_BLOCK.sub(unwrap, usfm_text)

    if not changes:
        changes.append(("no_op", "no compatibility transforms applied"))
    return normalized, changes
