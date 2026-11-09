# Scripture retrieval v1 — validation report

Date: 2026-11-08
Database: `data/discern.db`
Translation: `WEBP` (World English Bible Protestant Edition)
Environment: Python 3.14.7, SQLite 3.50.4, FTS5 enabled
Scope: deterministic offline lookup, reference parsing, FTS5 search, and
same-chapter context. No LLM, embeddings, or external sources.

## Result

**PASS** — all 51 new retrieval tests and all 23 existing ingestion/parser
tests pass. Production data is unchanged: 66 books, 1 translation, 31,103
verses, 5 note-only rows. The FTS5 deep integrity check reports zero missing
rows, zero extra rows, and zero token mismatches.

## Migration safety

The migration was run first against a temporary copy of `data/discern.db`.
`index init` created the FTS5 table and triggers, and `index verify` returned
`ok: true` before production was touched.

Production before migration:

| Check | Result |
|---|---|
| Books | 66 |
| Translations | 1 |
| Verses | 31,103 |
| Note-only (`text = ''`) | 5 |
| FTS objects | 0 |
| SHA-256 | `8D03357031D0A4072F5FCC16F2A6AEA6352BBD09605A6E5D03F340EA62ADAF2E` |

Production after additive migration:

| Check | Result |
|---|---|
| Books | 66 |
| Translations | 1 |
| Verses | 31,103 |
| Note-only (`text = ''`) | 5 |
| FTS objects | 8 (FTS table + 4 shadow tables + 3 triggers) |
| `PRAGMA integrity_check` | `ok` |
| `PRAGMA foreign_key_check` | no rows |
| SHA-256 | `667CA894B64107BA55DF8CC84645A3832EC0266595A1BCF79634DD08F3177C5B` |

The file hash changes because new FTS5 objects are appended; no existing
table was altered or dropped, and all Scripture row counts are identical.
`data/webp_usfm/` was not modified.

## Commands and results

### New retrieval tests

```powershell
.venv\Scripts\python.exe test_reference_parser.py   # 18 passed
.venv\Scripts\python.exe test_retrieval.py          # 25 passed
.venv\Scripts\python.exe test_retrieval_schema.py   # 8 passed
```

Coverage includes:

- valid references, ranges, chapters, numbered books, abbreviations,
  case/whitespace/dash variants, one-chapter books;
- unknown/ambiguous books, out-of-range/reversed/cross-chapter/list
  references, empty input, unknown translation;
- exact text and metadata fidelity, note-only rows, `get_passage` regression;
- context ordering, range edges, chapter boundaries, note-only context,
  invalid windows;
- keyword search, exact phrase search, AND semantics, BM25 ordering, limits,
  empty/punctuation/malformed FTS input, SQL injection strings;
- note-only exclusion and translation-ID scoping with a second translation;
- initial index build, insert/update/delete trigger sync, full reimport,
  full rebuild, idempotent init, phantom/missing index rows;
- quick-status vs deep-verify distinction: a bypassed update trigger leaves
  counts equal (quick status passes) while deep verification fails.

### Existing regression tests

```powershell
.venv\Scripts\python.exe test_ingest_pipeline.py    # 9 checks passed
.venv\Scripts\python.exe test_usfm_compat.py        # 4 checks passed
.venv\Scripts\python.exe test_usj_transformer.py    # 9 checks passed
.venv\Scripts\python.exe test_parser.py             # passed
.venv\Scripts\python.exe validate_ingest.py         # 66 books / 1,189 chapters / 31,103 verses
```

`validate_ingest.py` independently re-derives text from the raw USFM files and
reported 0 text mismatches after the migration. No existing ingestion, parser,
or passage lookup behavior changed.

### Index administration

```powershell
.venv\Scripts\python.exe retrieval_schema.py init
.venv\Scripts\python.exe retrieval_schema.py status
.venv\Scripts\python.exe retrieval_schema.py verify
.venv\Scripts\python.exe retrieval_schema.py rebuild
```

Quick status on production:

```json
{
  "check": "quick",
  "fts_table": true,
  "triggers": {
    "verses_fts_ai": true,
    "verses_fts_ad": true,
    "verses_fts_au": true
  },
  "content_rows": 31103,
  "indexed_rows": 31103,
  "counts_match": true,
  "per_translation": [
    {"abbreviation": "WEBP", "content_rows": 31103, "indexed_rows": 31103}
  ],
  "ok": true
}
```

Deep verification on production:

```json
{
  "check": "deep",
  "ok": true,
  "fts_table": true,
  "triggers": {"verses_fts_ai": true, "verses_fts_ad": true, "verses_fts_au": true},
  "content_rows": 31103,
  "indexed_rows": 31103,
  "per_translation": [
    {"abbreviation": "WEBP", "content_rows": 31103, "indexed_rows": 31103}
  ],
  "checks": {
    "integrity_check": true,
    "rowid_sets_match": true,
    "tokens_match": true
  },
  "missing_index_rowids": [],
  "missing_index_count": 0,
  "extra_index_rowids": [],
  "extra_index_count": 0,
  "token_mismatch_count": 0,
  "token_mismatch_examples": [],
  "errors": []
}
```

## CLI examples

### Exact lookup

```powershell
.venv\Scripts\python.exe retrieval_cli.py lookup "John 3:16-18"
```

```
John 3:16-18 (WEBP, 3 verse(s))
  John 3:16  [verse_id=119446]
    For God so loved the world, that he gave his only born Son, that whoever believes in him should not perish, but have eternal life.
  John 3:17  [verse_id=119447]
    For God didn’t send his Son into the world to judge the world, but that the world should be saved through him.
  John 3:18  [verse_id=119448]
    He who believes in him is not judged. He who doesn’t believe has been judged already, because he has not believed in the name of the only born Son of God.
```

### Keyword search

```powershell
.venv\Scripts\python.exe retrieval_cli.py search "shepherd" --limit 5
```

```
1. John 10:11  [rank=-9.740588, verse_id=119802]
2. Psalms 23:1  [rank=-8.515559, verse_id=107546]
3. Ezekiel 34:23  [rank=-8.438054, verse_id=114646]
4. John 10:2  [rank=-7.654718, verse_id=119793]
5. Zechariah 13:7  [rank=-7.516669, verse_id=116376]
```

BM25 rank is ascending; lower is better.

### Exact phrase search

```powershell
.venv\Scripts\python.exe retrieval_cli.py search "love your enemies" --phrase --limit 5
```

```
1. Luke 6:27  [rank=-10.602804, verse_id=118483]
2. Matthew 5:44  [rank=-8.464502, verse_id=116588]
3. Luke 6:35  [rank=-7.635354, verse_id=118491]
```

Bare `search "love your enemies"` uses AND semantics and also returns
Judges 5:31, which contains all three words but not the phrase. Use
`--phrase` or quote the phrase in the API (`'"love your enemies"'`).

### Context

```powershell
.venv\Scripts\python.exe retrieval_cli.py context "John 3:16" --before 2 --after 2
```

```
BEFORE:
  John 3:14 ... John 3:15 ...
MATCHED:
  John 3:16 ...
AFTER:
  John 3:17 ... John 3:18 ...
```

Matched verses stay separate from `before`/`after`, and all rows are from
John 3.

### Note-only verse

```powershell
.venv\Scripts\python.exe retrieval_cli.py lookup "Luke 17:36"
```

```
Luke 17:36 (WEBP, 1 verse(s))
  Luke 17:36  [verse_id=118997]
    <note-only: no verse text>
```

Structured output marks the row with `"note_only": true` and a `text` of `""`.

### JSON output

`lookup`, `search`, and `context` accept `--json`. Example fragment:

```json
{
  "verse_id": 107546,
  "book_id": 19,
  "book": "Psalms",
  "usfm_code": "PSA",
  "chapter": 23,
  "verse": 1,
  "text": "The LORD is my shepherd; I shall lack nothing.",
  "translation": "WEBP",
  "note_only": false,
  "reference": "Psalms 23:1"
}
```

## Files changed

New files:

- `retrieval/__init__.py`
- `retrieval/errors.py`
- `retrieval/models.py`
- `retrieval/references.py`
- `retrieval/repository.py`
- `retrieval/search.py`
- `retrieval/schema.py`
- `retrieval/api.py`
- `retrieval_cli.py`
- `retrieval_schema.py`
- `test_support.py`
- `test_reference_parser.py`
- `test_retrieval.py`
- `test_retrieval_schema.py`
- `docs/retrieval-architecture.md`
- `docs/retrieval-validation-report.md`
- `docs/superpowers/plans/2026-11-08-scripture-retrieval-v1.md`

Data change:

- `data/discern.db` (gitignored): additive `verses_fts` table, shadow tables,
  and three synchronization triggers. Existing rows untouched.

No existing Python module was modified:
`database.py`, `scripture.py`, `ingest_webp.py`, `validate_ingest.py`, and the
ingestion tests are unchanged.

## Remaining limitations

- Cross-chapter ranges and reference lists are rejected in v1 by design.
- One-chapter books use `Jude 4` = verse 4 and `Jude 1` = whole chapter.
- No stemming, synonyms, fuzzy matching, snippets/highlighting, or relevance
  tuning beyond BM25.
- Translation abbreviations are exact/case-sensitive; only WEBP exists today.
- Quick status cannot prove stale text is absent. Run `index verify` for the
  deep token-level check; `index rebuild` repairs drift.
- The search index must be initialized once per database; triggers then keep
  it synchronized across reimports.
- No HTTP/mobile wrapper yet; the Python API returns JSON-ready dictionaries.
