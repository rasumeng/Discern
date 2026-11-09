# Scripture retrieval v1 — architecture

## Purpose

Discern retrieval answers two questions entirely offline:

1. What does a named reference say? (`John 3:16`, `John 3:16-18`, `Psalm 23`)
2. Which verses contain these words or this exact phrase?

It returns structured data only. It does not interpret, summarize, call an
LLM, use embeddings, or read commentary.

## Scope

- Translation: WEBP only. The schema and search code are translation-aware.
- Reference forms: one verse, same-chapter range, whole chapter.
- Explicitly unsupported in v1: cross-chapter ranges, reference lists,
  translations other than those present in `translations`.
- Scripture source: existing SQLite `books`, `translations`, `verses`.

## Modules

| File | Responsibility |
|---|---|
| `retrieval/errors.py` | Typed failures; no silent fallbacks |
| `retrieval/models.py` | `Verse`, `Passage`, `PassageContext`, `SearchResult` |
| `retrieval/references.py` | Alias map, reference parsing, DB resolution/validation |
| `retrieval/repository.py` | Parameterized verse lookup and context queries |
| `retrieval/search.py` | Safe FTS5 query compiler and BM25 search |
| `retrieval/schema.py` | Additive FTS5 migration, quick status, deep verify, rebuild |
| `retrieval/api.py` | Public `lookup_reference`, `search_scripture`, `get_passage_context` |
| `retrieval_cli.py` | Human/JSON CLI demo |
| `retrieval_schema.py` | Index administration entry point |

## Data flow

### Reference lookup

1. `parse_reference(raw, connection, translation)` normalizes whitespace and
   dash characters, rejects lists and cross-chapter ranges, and extracts the
   book text and numbers.
2. The book text is normalized (case-folded, periods and spaces removed,
   Roman/ordinal numbered-book prefixes converted) and resolved against a map
   built from:
   - database canonical names (`books.name`),
   - USFM codes (`books.usfm_code`),
   - the explicit `BOOK_ALIASES` table.
3. Ambiguous aliases (`Jo`, `Ph`, `J`, ...) raise `AmbiguousBookError`.
   Unknown aliases raise `UnknownBookError`. Neither is guessed.
4. The selected translation is resolved by `abbreviation`, then chapter and
   verse bounds are validated against that translation's rows. A range must
   contain every requested verse.
5. `repository.fetch_passage` runs a parameterized query, orders by verse, and
   returns a `Passage` of `Verse` objects with exact database text.

### Context

`get_passage_context` fetches the matched passage, then separately fetches up
to `before` and `after` existing verses from the **same chapter only**.
Chapter references have empty context. Boundaries clamp naturally, so no
chapter is crossed and no foreign verse is substituted.

### Search

1. `compile_fts_query` scans the query into whitespace-separated words and
   double-quoted phrases. Every chunk is wrapped in double quotes and joined
   with `AND`; FTS5 operators, wildcards, parentheses, and punctuation never
   reach FTS5 as syntax. An unclosed quote is treated as a phrase to the end.
2. `search` resolves the translation, checks quick index consistency, and runs
   a parameterized `MATCH` query.
3. Results are ranked by `bm25(verses_fts)` ascending, then canonical order
   (`book_order`, `chapter`, `verse`). `rank` is the raw BM25 value: lower is
   better.
4. `v.translation_id = ?` scopes every search. `v.text <> ''` excludes
   note-only rows.

## FTS5 schema

```
verses_fts (external content)
  content='verses'
  content_rowid='id'
  tokenize='unicode61 remove_diacritics 2'
```

Triggers `verses_fts_ai`, `verses_fts_ad`, and `verses_fts_au` keep the index
synchronized on insert, delete, and update, including the ingestion pipeline's
delete-and-reinsert reimports. No existing table is altered.

The index contains rows for every translation. Search remains scoped by
translation ID, so adding another translation later does not leak into WEBP
results. The tokenizer does not stem, which keeps quoted phrase searches
literal (`love` does not match `loving`).

### Creating and rebuilding

```powershell
.venv\Scripts\python.exe retrieval_schema.py init
.venv\Scripts\python.exe retrieval_schema.py rebuild
.venv\Scripts\python.exe retrieval_schema.py status
.venv\Scripts\python.exe retrieval_schema.py verify
```

Equivalent through the demo CLI: `retrieval_cli.py index <action>`.

- `init` creates the virtual table and triggers, then rebuilds when the index
  is new or its document count differs from `verses`.
- `rebuild` runs FTS5's `rebuild` command from the content table.
- `status` is a quick structural/count check.
- `verify` is the deep check.

### Quick status vs deep verification

`COUNT(*)` and `rowid` scans on an external-content FTS table may be answered
from the content table even when the index is empty. Quick status therefore
uses the `verses_fts_docsize` shadow table for indexed counts. It checks:

- the FTS table exists,
- all three triggers exist,
- indexed document count equals `verses` count,
- per-translation content/index counts match.

Deep verification additionally:

1. runs FTS5 `integrity-check`,
2. compares verse IDs with indexed document IDs in both directions,
3. builds a temporary shadow FTS5 index from the current `verses.text`,
4. compares grouped token instances `(doc, term, column, count)` in both
   directions.

Only step 4 detects stale text when row counts and IDs still match. A bypassed
update trigger is therefore a quick-status pass but a deep-verify failure.
Tests pin this distinction.

## API

```python
from retrieval import lookup_reference, search_scripture, get_passage_context

passage = lookup_reference("John 3:16")
results = search_scripture("love your enemies", limit=10)       # AND words
phrase  = search_scripture('"love your enemies"', limit=10)     # exact phrase
context = get_passage_context("John 3:16", before=2, after=2)
```

All models expose `to_dict()`; verse dictionaries include `verse_id`,
`book_id`, canonical `book`, `usfm_code`, `chapter`, `verse`, exact `text`,
`translation`, `note_only`, and `reference`.

## Error model

`RetrievalError` is the base. Invalid/unsupported/ambiguous/unknown references
and out-of-range chapters/verses have their own subclasses. Search queries use
`InvalidQueryError`; missing or stale indexes use `SearchIndexError`. Bad
windows and limits use `InvalidArgumentError`. Callers never receive a
different reference or translation silently.

## Testing strategy

- `test_support.py` snapshots the production database into temporary files,
  or imports from USFM if the database is absent. Tests never write to
  `data/discern.db`.
- `test_reference_parser.py` — valid forms, abbreviations, numbered books,
  ambiguity, bounds, unsupported forms, injection text.
- `test_retrieval.py` — exact lookup, metadata, note-only rows, ranges,
  chapters, context boundaries, keyword/phrase search, ranking, limits,
  malformed/injection queries, note-only exclusion, translation-ID scoping.
- `test_retrieval_schema.py` — initial build, insert/update/delete sync, full
  reimport, quick-vs-deep distinction, phantom/missing rows, rebuild,
  idempotency, per-translation counts.

## Limitations

- No cross-chapter ranges or multi-reference lists (explicit errors).
- One-chapter books: `Jude 4` is verse 4; `Jude 1` is the whole chapter.
- No stemming, synonyms, fuzzy matching, or relevance tuning beyond BM25.
- No LLM, embeddings, commentary, or external sources.
- Translation abbreviations are exact and case-sensitive.
- The index is local to the SQLite database and must be initialized once per
  database after the migration; triggers then maintain it.
