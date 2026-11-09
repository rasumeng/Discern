"""Edge-case and regression tests for the transformer.

Run directly (`python test_usj_transformer.py`) or with pytest.
"""

from usj_transformer import collect_verses


def test_verse_across_paragraphs():
    """A verse can continue in another paragraph."""

    sample_usj = {
        "type": "USJ",
        "content": [
            {
                "type": "para",
                "marker": "p",
                "content": [
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 1:1",
                        "number": "1",
                    },
                    "The first part ",
                ],
            },
            {
                "type": "para",
                "marker": "q1",
                "content": [
                    "continues here.",
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 1:2",
                        "number": "2",
                    },
                    "The next verse.",
                ],
            },
        ],
    }

    verses = collect_verses(sample_usj)

    assert len(verses) == 2
    assert verses[0]["text"] == "The first part continues here."
    assert verses[0]["book"] == "TST"
    assert verses[0]["chapter"] == 1
    assert verses[0]["verse"] == 1
    assert verses[1]["text"] == "The next verse."

    print("Cross-paragraph test passed!")


def test_heading_is_excluded():
    """Editorial headings must not become Scripture."""

    sample_usj = {
        "type": "USJ",
        "content": [
            {
                "type": "para",
                "marker": "p",
                "content": [
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 1:1",
                        "number": "1",
                    },
                    "First verse.",
                ],
            },
            {
                "type": "para",
                "marker": "s1",
                "content": ["An editorial heading"],
            },
            {
                "type": "para",
                "marker": "p",
                "content": [
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 1:2",
                        "number": "2",
                    },
                    "Second verse.",
                ],
            },
        ],
    }

    verses = collect_verses(sample_usj)

    assert len(verses) == 2
    assert verses[0]["text"] == "First verse."
    assert verses[1]["text"] == "Second verse."
    assert all("heading" not in v["text"] for v in verses)

    print("Heading exclusion test passed!")


def test_unsupported_scripture_paragraph():
    """Unknown Scripture paragraphs must not be silently ignored."""

    sample_usj = {
        "type": "USJ",
        "content": [
            {
                "type": "para",
                "marker": "unknown",
                "content": [
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 1:1",
                        "number": "1",
                    },
                    "This verse must not disappear.",
                ],
            },
        ],
    }

    try:
        collect_verses(sample_usj)
    except ValueError as error:
        assert "unknown" in str(error)
        print("Unsupported paragraph detection passed!")
    else:
        raise AssertionError(
            "Expected ValueError for unsupported Scripture paragraph"
        )


def test_footnote_content_is_excluded():
    """Footnote text must never leak into verse text."""

    sample_usj = {
        "type": "USJ",
        "content": [
            {
                "type": "para",
                "marker": "p",
                "content": [
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 1:1",
                        "number": "1",
                    },
                    "In the beginning ",
                    {
                        "type": "note",
                        "marker": "f",
                        "content": [
                            {"type": "char", "marker": "fr",
                             "content": ["1:1 "],
                             },
                            {"type": "char", "marker": "ft",
                             "content": [
                                 "The Hebrew word is \\+wh Elohim\\+wh*"
                             ]},
                        ],
                    },
                    "God created.",
                ],
            },
        ],
    }

    verses = collect_verses(sample_usj)

    assert len(verses) == 1
    assert verses[0]["text"] == "In the beginning God created."
    print("Footnote exclusion test passed!")


def test_attributes_do_not_leak_into_text():
    """Strong-number attributes on wordlist markers are metadata."""

    sample_usj = {
        "type": "USJ",
        "content": [
            {
                "type": "para",
                "marker": "p",
                "content": [
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 1:1",
                        "number": "1",
                    },
                    {
                        "type": "char",
                        "marker": "w",
                        "attributes": {"strong": "H430"},
                        "content": ["God"],
                    },
                    " created.",
                ],
            },
        ],
    }

    verses = collect_verses(sample_usj)

    assert verses[0]["text"] == "God created."
    assert "strong" not in verses[0]["text"]
    print("Attribute exclusion test passed!")


def test_chapter_tracking():
    """Verse chapter comes from the reference, not position."""

    sample_usj = {
        "type": "USJ",
        "content": [
            {
                "type": "para",
                "marker": "p",
                "content": [
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 2:5",
                        "number": "5",
                    },
                    "Chapter two.",
                ],
            },
        ],
    }

    verses = collect_verses(sample_usj)

    assert verses[0]["chapter"] == 2
    assert verses[0]["verse"] == 5
    assert verses[0]["reference"] == "TST 2:5"
    print("Chapter tracking test passed!")


def test_footer_only_verse_is_flagged_not_lost():
    """A verse marker with only footnote content survives as empty."""

    sample_usj = {
        "type": "USJ",
        "content": [
            {
                "type": "para",
                "marker": "p",
                "content": [
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 17:36",
                        "number": "36",
                    },
                    {
                        "type": "note",
                        "marker": "f",
                        "content": [
                            {"type": "char", "marker": "ft",
                             "content": ["TR adds a verse"]}
                        ],
                    },
                ],
            },
        ],
    }

    verses = collect_verses(sample_usj)

    assert len(verses) == 1
    assert verses[0]["reference"] == "TST 17:36"
    assert verses[0]["text"] == ""
    assert verses[0]["note_only"] is True
    print("Note-only verse flag test passed!")


def test_em_dash_joins_without_space():
    """Words joined by a dash must not gain whitespace."""

    sample_usj = {
        "type": "USJ",
        "content": [
            {
                "type": "para",
                "marker": "p",
                "content": [
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 1:1",
                        "number": "1",
                    },
                    "your face\u2014even",
                ],
            },
        ],
    }

    verses = collect_verses(sample_usj)

    assert verses[0]["text"] == "your face\u2014even"
    print("Em-dash test passed!")


def test_verse_range_reference_rejected():
    """Verse ranges need explicit handling, not silent dropping."""

    sample_usj = {
        "type": "USJ",
        "content": [
            {
                "type": "para",
                "marker": "p",
                "content": [
                    {
                        "type": "verse",
                        "marker": "v",
                        "sid": "TST 1:3-4",
                        "number": "3-4",
                    },
                    "Combined verses",
                ],
            },
        ],
    }

    try:
        collect_verses(sample_usj)
    except ValueError as error:
        assert "range" in str(error)
        print("Verse range rejection passed!")
    else:
        raise AssertionError("Expected ValueError for verse range")


if __name__ == "__main__":
    test_verse_across_paragraphs()
    test_heading_is_excluded()
    test_unsupported_scripture_paragraph()
    test_footnote_content_is_excluded()
    test_attributes_do_not_leak_into_text()
    test_chapter_tracking()
    test_footer_only_verse_is_flagged_not_lost()
    test_em_dash_joins_without_space()
    test_verse_range_reference_rejected()
    print("\nAll transformer tests passed!")
