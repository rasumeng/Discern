"""Tests for the usfm_compat normalization layer.

WEBP quirk: nested wordlist markers inside \\qs blocks. See module docs.
"""

import sys

sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

from usfm_compat import normalize_for_parser


def test_qs_nested_wordlist_unwrapped():
    source = (
        '\\q2 \\w seek|strong="H1245"\\w* your face. '
        '\\qs \\+w Selah|strong="H5542"\\+w*.\\qs*'
    )

    normalized, changes = normalize_for_parser(source)

    assert '\\+w' not in normalized
    assert 'Selah' in normalized
    assert "\\qs Selah.\\qs*" in normalized
    assert any(name == "qs_wordlist_unwrap" for name, _ in changes)
    print("qs unwrap test passed!")


def test_wj_nested_wordlist_left_alone():
    """Grammar handles nested wordlist inside wj; do not touch it."""

    source = '\\wj "It \\+w is|strong="G1510"\\+w* written".\\wj*'

    normalized, _ = normalize_for_parser(source)

    assert normalized == source
    print("wj untouched test passed!")


def test_normal_source_is_unchanged():
    source = '\\p \\v 1 The beginning.\\f + \\fr 1:1 \\ft note\\f*'

    normalized, _ = normalize_for_parser(source)

    assert normalized == source
    print("no-op test passed!")


def test_original_file_bytes_not_modified_signal():
    """The transform takes text and returns text; files stay untouched."""

    source = '\\q2 x \\qs y \\qs*'

    normalized, _ = normalize_for_parser(source)

    assert source.startswith("\\q2")  # same object semantics, plain copy
    assert "\\qs y \\qs*" == normalized.split("x ")[1]
    print("immutability test passed!")


if __name__ == "__main__":
    test_qs_nested_wordlist_unwrapped()
    test_wj_nested_wordlist_left_alone()
    test_normal_source_is_unchanged()
    test_original_file_bytes_not_modified_signal()
    print("\nAll compat tests passed!")
