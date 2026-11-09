"""
Verse extraction from USJ (the usfm-grammar JSON tree).

Rules:
- Only paragraphs whose marker is in SCRIPTURE_PARAGRAPHS are traversed.
  Everything else (headings, section notes, blank paragraphs, tables,
  toc entries) is editorial or structural and is excluded. If any
  excluded paragraph nevertheless contains a verse, extraction raises
  instead of silently discarding Scripture.
- Footnotes and cross references (\\f, \\fe, \\e) are excluded entirely,
  including the lexical data nested inside them (\\+h, \\+w, ...).
- Verse text is preserved character by character; only whitespace is
  normalized (runs collapsed to single spaces), with paragraph and
  chapter boundaries treated as whitespace so words cannot merge.
"""

EDITORIAL_PARAGRAPHS = {
    "s_act", "s1", "s2", "s3", "s4", "sx",  # section headings
    "mt1", "mt2", "mt3", "mt4",            # main titles
    "ms1", "ms2", "ms3",                   # major section headings
    "sp",                                  # speaker / text block label
    "cl",
    "h", "toc1", "toc2", "toc3",           # file metadata
    "ide", "imt1", "rem",                  # header info
}

SCRIPTURE_PARAGRAPHS = {
    "p",   # standard paragraph
    "m",   # paragraph, no first line indent (continuation)
    "mi",  # indented paragraph
    "nb",  # no break paragraph
    "q",   # poetry (generic)
    "q1", "q2", "q3", "q4", "q5", "q6",   # poetry levels
    "pi1", "pi2",                          # prose indented
    "li1", "li2",                          # liturgy / lists
}


def extract_text(node):
    """Plain text of a node, whitespace preserved, excluding attributes."""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(extract_text(item) for item in node)
    if isinstance(node, dict):
        node_type = node.get("type")
        if node_type == "note":
            return ""
        if node_type == "verse":
            return ""
        return extract_text(node.get("content", []))
    return ""


def contains_verse_marker(node):
    """Whether a USJ structure contains a verse start."""
    if isinstance(node, list):
        return any(contains_verse_marker(item) for item in node)
    if isinstance(node, dict):
        if node.get("type") == "verse" and node.get("sid"):
            return True
        return contains_verse_marker(node.get("content", []))
    return False


def collect_verses(usj):
    """Extract verses from a USJ tree (one book).

    Returns a list of dicts:
        {"chapter": int, "verse": int, "reference": "MAT 1:1", "text": str}
    Raises ValueError on scripture found in unsupported structures.
    """
    verses = []
    current_verse = None

    def start_verse(verse_node):
        nonlocal current_verse
        reference = verse_node.get("sid")
        if not reference:
            raise ValueError(
                f"Verse marker without sid: {verse_node!r}"
            )
        book, chapter, number = _parse_reference(verse_node, reference)
        current_verse = {
            "reference": reference,
            "book": book,
            "chapter": chapter,
            "verse": number,
            "text_parts": [],
        }

    def save_verse():
        nonlocal current_verse
        if current_verse is not None:
            raw_text = "".join(current_verse["text_parts"])
            folded = " ".join(raw_text.split())
            if not folded:
                # Trailing whitespace-only verse is empty; keep it but flag
                current_verse["empty"] = True
            current_verse["text"] = folded
            del current_verse["text_parts"]
            verses.append(current_verse)
            current_verse = None

    def walk_verse_text(node):
        """Text excluding notes; verse markers inside notes are ignored."""
        if isinstance(node, str):
            if current_verse is not None:
                current_verse["text_parts"].append(node)
            return
        if isinstance(node, list):
            for item in node:
                walk_verse_text(item)
            return
        if not isinstance(node, dict):
            return
        node_type = node.get("type")
        if node_type in ("note", "figure"):
            return
        if node_type == "verse":
            save_verse()
            start_verse(node)
            return
        if node_type == "chapter":
            raise ValueError(
                "Chapter break inside open verse text "
                f"({current_verse['reference']} if closed): "
                f"chapter {node.get('number')!r} begins mid-verse"
            )
        # attributes (strong numbers) are keys, never content
        walk_verse_text(node.get("content", []))

    def walk(node):
        nonlocal current_verse
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        node_type = node.get("type")
        if node_type == "para":
            marker = node.get("marker")
            if marker not in SCRIPTURE_PARAGRAPHS:
                if contains_verse_marker(node):
                    raise ValueError(
                        f"Unsupported paragraph contains Scripture: "
                        f"{marker!r}"
                    )
                return
            # whitespace boundary so neighboring paragraphs cannot merge
            if current_verse is not None:
                current_verse["text_parts"].append("\n")
            walk_verse_text(node.get("content", []))
            return
        if node_type == "verse":
            raise ValueError(
                f"Verse marker outside any supported paragraph: "
                f"{node.get('sid')!r}"
            )
        # "book" wrapper and anything else structural: descend
        walk(node.get("content", []))

    walk(usj.get("content", []))
    save_verse()

    # Verse markers whose entire content is a footnote (e.g. LUK 17:36 in
    # WEBP: "Some Greek manuscripts add...") produce empty text here: the
    # marker exists in the source but no Scripture body. They are kept and
    # flagged so the importer reports them instead of failing silently.
    for verse in verses:
        verse["note_only"] = verse["text"] == ""

    return verses


def _parse_reference(verse_node, reference):
    parts = reference.split(" ")
    if len(parts) != 2 or ":" not in parts[1]:
        raise ValueError(f"Unsupported verse reference: {reference!r}")
    book, ref = parts
    chapter, _, number = ref.partition(":")
    chapter = int(chapter)
    if "-" in number:
        raise ValueError(
            "Verse ranges are unsupported by the database schema "
            f"({reference!r}); "
            "extend the schema or split the range explicitly"
        )
    return book, chapter, int(number)
