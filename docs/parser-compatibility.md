# WEBP USFM parser compatibility fixes

## Environment

- `usfm-grammar` 3.2.1, `tree-sitter-usfm3` 3.2.1 (per `requirements.txt`)
- Source: `data/webp_usfm/*.usfm`, 66 books (WEBP), read-only

## Symptom

`USFMParser(...).to_usj()` raised `ParsingError` for Psalms (42 reported
error locations) and for Habakkuk. Matthew, Genesis, and the other 63
books parsed cleanly.

## Root cause

17 poetic lines in Psalms (14) and Habakkuk (3) contain a nested
wordlist marker **inside a `\qs` character block**:

```
\q2 ... your face—even \w Jacob|strong="H3290"\w*. \qs \+w Selah|strong="H5542"\+w*.\qs*
```

`\+w ... \+w*` is a USFM 3.0 nested marker intended for footnote
commentary. `usfm-grammar`'s grammar allows it inside footnotes (`\f`)
and inside `\wj` (words of Jesus, used hundreds of times in the NT), but
**not inside the `\qs` character marker**, so the parser rejects the
line with a cascade of "unexpected `+`", "unexpected `.`",
"unexpected `|strong=..." errors.

The error is a grammar restriction, not corrupt source text: `Selah.` is
Scripture and must be preserved.

## Fix

`usfm_compat.normalize_for_parser(text)` takes the file text in memory
and, **only inside `\qs ... \qs*` blocks**, unwraps each nested wordlist
marker to its visible word:

```
\qs \+w Selah|strong="H5542"\+w*. \qs*   ->   \qs Selah. \qs*
```

- The strong-number attribute is lexical metadata, not verse text; it is
  dropped together with the marker (attributes on ordinary `\w` markers
  are untouched).
- Files under `data/webp_usfm/` are **never modified**. The transformed
  copy exists only during the import/parse.
- Every applied change is returned and logged by the importer
  (`PSA: qs_wordlist_unwrap — 14 block(s)`, `HAB: ... — 3 block(s)`).
- The function is a no-op for the other 64 books.

## Verification

- `test_usfm_compat.py` covers unwrapping, the `\wj` no-op, and the
  plain-source no-op.
- `test_ingest_pipeline.py::test_psalm_selah_marker_preserved` asserts
  PSA 3:2 ends with `Selah.` and contains no `\+w` or `strong=` residue.
- Psalms now parses with 0 errors and yields 150 chapters / 2,461
  verses; Habakkuk yields 3 / 56.
