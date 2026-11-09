# WEBP ingestion — validation report

Date: 2026-11-05
Database: `data/discern.db`, translation `WEBP`
Sources: `data/webp_usfm/*.usfm` (read-only, unmodified)

## Result

**PASS** — 66 books, 1,189 chapters, 31,103 verses, and 0 text
mismatches against an independent extraction of the raw USFM.

| Check | Target (source audit) | Result |
|---|---|---|
| Books | 66 | 66 |
| Chapters | 1,189 | 1,189 |
| Verse markers | 31,103 | 31,103 |
| Bridge/range verses (`\v 3-4`) | 0 | 0 |
| Duplicate references | 0 | 0 |
| Out-of-order references | 0 | 0 |
| Text mismatches vs naive extraction | 0 | 0 |
| Unresolved parser errors | 0 | 0 |
| Parser warnings | 0 | 0 |

Empty verse texts are limited to verse markers whose entire source
content is a footnote (the WEBP "some Greek manuscripts add..." notes).
They are kept so the verse numbering survives, and are reported:

- `LUK 17:36`
- `ACT 8:37`
- `ACT 15:34`
- `ACT 24:7`
- `ROM 16:25`

Every other verse has non-empty text.

## How the source is compared to the database

`validate_ingest.py` does not use `usfm-grammar` or the transformer. It
re-reads each USFM file line by line with regular expressions, strips
footnotes/cross-references, wordlist attributes, and markers, then
compares the resulting text word-for-word with the SQLite rows. This
catches dropped words, leaked footnote text, punctuation damage, and
wrong joins — not just count differences. It also checks per-book
chapter/verse counts against the raw `\c` and `\v` markers, uniqueness
and ordering, and verses present in the source but missing from the DB.

## Representative passages (exact text checked by test)

| Reference | Genre | Expected text |
|---|---|---|
| GEN 1:1 | Hebrew narrative | `In the beginning, God created the heavens and the earth.` |
| PSA 23:1 | Poetry | `The LORD is my shepherd; I shall lack nothing.` |
| PSA 3:2 | Poetry + Selah (`\qs`, compat fix) | `... "There is no help for him in God." Selah.` |
| MAT 5:3 | Gospel, words of Jesus (`\wj`, nested `\+w`) | `"Blessed are the poor in spirit, for theirs is the Kingdom of Heaven.` |
| JHN 11:35 | Gospel, minimal verse | `Jesus wept.` |
| ROM 8:28 | Epistle | `We know that all things work together for good ...` |
| HAB 3:3 | Prophetic poetry, Selah | `God came from Teman ... Selah. His glory covered the heavens ...` |
| REV 1:8 | Apocalyptic, inline footnote | `"I am the Alpha and the Omega," says the Lord God, ...` |

## Normalization applied

- `PSA`: `qs_wordlist_unwrap` — 14 `\qs` blocks.
- `HAB`: `qs_wordlist_unwrap` — 3 `\qs` blocks.
- No other book required any transformation. See
  `docs/parser-compatibility.md` for the root cause.
- Whitespace: runs collapsed to single spaces; paragraph/chapter
  boundaries treated as a space so words never merge. Non-breaking
  spaces in the source become plain spaces. No visible text is removed.

## Excluded by design (not Scripture text)

Editorial headings (`\s*`, `\ms*`, `\mt*`, `\sp`, `\cl`, `\d`), file
metadata (`\h`, `\toc*`, `\ide`), footnotes (`\f ... \f*`), and
cross-references (`\x ... \x*`) are excluded from verse text. If a
non-scripture paragraph ever contains a verse marker, extraction raises
instead of silently discarding it. A verse found outside a supported
paragraph, a verse range, or an unparseable book aborts the whole import.

## Idempotency

`run_import` deletes and re-inserts verses for the WEBP translation in a
single transaction. Running `ingest_webp.py` twice leaves the totals
unchanged (automated test `test_import_is_idempotent`), and a failure at
any point rolls the transaction back to the previous complete state.

## Per-book counts

| Book | Ch | V | Book | Ch | V | Book | Ch | V |
|---|---|---|---|---|---|---|---|---|
| GEN | 50 | 1533 | 1CH | 29 | 942 | MAT | 28 | 1071 |
| EXO | 40 | 1213 | 2CH | 36 | 822 | MRK | 16 | 678 |
| LEV | 27 | 859 | EZR | 10 | 280 | LUK | 24 | 1151 |
| NUM | 36 | 1288 | NEH | 13 | 406 | JHN | 21 | 879 |
| DEU | 34 | 959 | EST | 10 | 167 | ACT | 28 | 1007 |
| JOS | 24 | 658 | JOB | 42 | 1070 | ROM | 16 | 434 |
| JDG | 21 | 618 | PSA | 150 | 2461 | 1CO | 16 | 437 |
| RUT | 4 | 85 | PRO | 31 | 915 | 2CO | 13 | 257 |
| 1SA | 31 | 810 | ECC | 12 | 222 | GAL | 6 | 149 |
| 2SA | 24 | 695 | SNG | 8 | 117 | EPH | 6 | 155 |
| 1KI | 22 | 816 | ISA | 66 | 1292 | PHP | 4 | 104 |
| 2KI | 25 | 719 | JER | 52 | 1364 | COL | 4 | 95 |
| | | | LAM | 5 | 154 | 1TH | 5 | 89 |
| | | | EZK | 48 | 1273 | 2TH | 3 | 47 |
| | | | DAN | 12 | 357 | 1TI | 6 | 113 |
| | | | HOS | 14 | 197 | 2TI | 4 | 83 |
| | | | JOL | 3 | 73 | TIT | 3 | 46 |
| | | | AMO | 9 | 146 | PHM | 1 | 25 |
| | | | OBA | 1 | 21 | HEB | 13 | 303 |
| | | | JON | 4 | 48 | JAS | 5 | 108 |
| | | | MIC | 7 | 105 | 1PE | 5 | 105 |
| | | | NAM | 3 | 47 | 2PE | 3 | 61 |
| | | | HAB | 3 | 56 | 1JN | 5 | 105 |
| | | | ZEP | 3 | 53 | 2JN | 1 | 13 |
| | | | HAG | 2 | 38 | 3JN | 1 | 14 |
| | | | ZEC | 14 | 211 | JUD | 1 | 25 |
| | | | MAL | 4 | 55 | REV | 22 | 404 |

## Commands

```powershell
# Import (single transaction, safe to rerun)
.venv\Scripts\python.exe ingest_webp.py

# Parse and validate only, no writes
.venv\Scripts\python.exe ingest_webp.py --dry-run

# Independent database validation
.venv\Scripts\python.exe validate_ingest.py

# Tests (no pytest required)
.venv\Scripts\python.exe test_usj_transformer.py
.venv\Scripts\python.exe test_usfm_compat.py
.venv\Scripts\python.exe test_ingest_pipeline.py
```
