# Scripture Retrieval v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add deterministic, offline WEBP Scripture lookup, reference parsing, FTS5 search, and passage context without changing existing Scripture data or ingestion behavior.

**Architecture:** A `retrieval/` package parses references against a DB-backed book alias map, reads verses through parameterized SQL, and searches an external-content FTS5 index (`verses_fts`) synchronized by triggers. An additive, idempotent schema module creates/rebuilds/verifies the index. Public dataclasses serialize to JSON-ready dicts.

**Tech Stack:** Python 3, SQLite 3.50 + FTS5, no new dependencies.

**Spec:** Approved retrieval plan in the session (2026-11-08), including deep FTS integrity verification and translation-ID-scoped search.

## Global Constraints

- Bible-only, WEBP-only for v1; no LLM, embeddings, commentary, or external sources.
- Never modify `data/webp_usfm/` or destructively alter existing `books`, `translations`, or `verses`.
- Preserve `scripture.get_passage()` behavior and all ingestion tests.
- Every reference/search error is explicit; no silent substitution or fabricated results.
- All SQL parameterized; user text never interpolated into SQL.
- Search is scoped by `translations.id`, not abbreviation text, so future translations cannot leak.
- Tests use temporary databases only.
- No new dependencies.

## File Structure

- `retrieval/__init__.py` — public API exports.
- `retrieval/errors.py` — typed errors.
- `retrieval/models.py` — `Translation`, `Verse`, `Passage`, `PassageContext`, `SearchResult`.
- `retrieval/references.py` — alias map, normalization, parser, resolution/validation.
- `retrieval/repository.py` — connection, translation lookup, verse queries, context queries.
- `retrieval/search.py` — safe FTS query compiler and BM25 search.
- `retrieval/schema.py` — FTS5 creation, triggers, quick status, deep verify, rebuild, CLI.
- `retrieval_cli.py` — lookup/search/context/index demo CLI.
- `test_support.py` — temporary DB helpers.
- `test_reference_parser.py` — parser tests.
- `test_retrieval.py` — lookup, context, search, translation scoping tests.
- `test_retrieval_schema.py` — indexing, sync, rebuild, deep-integrity tests.
- `docs/retrieval-architecture.md` — architecture/data flow.
- `docs/retrieval-validation-report.md` — commands/results/limitations.

## Review Focus

- A valid-looking reference resolving to the wrong book (e.g., `Jud`, `Jo`, `Phil`) — must be defined or rejected, never guessed.
- A range with a missing verse silently returning a shorter passage — must raise.
- Stale FTS text after an update without trigger sync — quick count checks pass; deep verify must fail.
- A second translation inserted later leaking into WEBP search — must be filtered by translation ID.
- Search input containing FTS operators/quotes/SQL fragments — must not raise SQL/FTS syntax errors or alter tables.

---

### Task 1: Models and errors

**Files:** Create `retrieval/errors.py`, `retrieval/models.py`, `retrieval/__init__.py` (exports only).

**Interfaces:**
- Errors: `RetrievalError`, `InvalidReferenceError`, `UnsupportedReferenceError`, `UnknownBookError`, `AmbiguousBookError`, `ReferenceOutOfRangeError`, `TranslationNotFoundError`, `InvalidQueryError`, `InvalidArgumentError`, `SearchIndexError`.
- Models: frozen dataclasses with exact fields below and `to_dict()`.
  - `Translation(id, name, abbreviation)`
  - `Verse(verse_id, book_id, book, usfm_code, chapter, verse, text, translation)` plus `note_only` and `reference` properties.
  - `Passage(reference, translation, verses)` plus `note_only_references`.
  - `PassageContext(reference, translation, matched, before, after)` plus `verses` property.
  - `SearchResult(verse, rank)`; `to_dict()` flattens verse fields plus `rank`.

- [ ] Write models/errors.
- [ ] Verify imports with `python -c "import retrieval"`.

### Task 2: Reference parser

**Files:** Create `retrieval/references.py`; test `test_reference_parser.py`.

**Interfaces:**
- `BOOK_ALIASES: dict[str, tuple[str, ...]]` keyed by USFM code.
- `AMBIGUOUS_ALIASES: dict[str, tuple[str, ...]]`.
- `Reference(input, book_id, book, usfm_code, chapter, start_verse, end_verse)` with `is_chapter`, `canonical`.
- `parse_reference(raw, conn, translation="WEBP") -> Reference`.

Behavior: case-insensitive names/codes/abbreviations; periods; flexible whitespace; dash variants; `1`/`I`/`First`; one-chapter books (`Jude 1` = chapter, `Jude 4` = verse 4); reject missing book/chapter, unknown/ambiguous books, out-of-range chapter/verse, reversed range, cross-chapter range, lists, empty input, injection text.

- [ ] Tests for all forms/errors (fail first).
- [ ] Implement parser.
- [ ] Run `python test_reference_parser.py`.

### Task 3: FTS5 schema, quick status, deep verification

**Files:** Create `retrieval/schema.py`; test `test_retrieval_schema.py`.

**Interfaces:**
- `FTS_TABLE = "verses_fts"`.
- `ensure_retrieval_schema(conn, rebuild=False) -> dict`.
- `rebuild_search_index(conn) -> dict`.
- `search_index_status(conn) -> dict` (quick: table/triggers/counts/per-translation counts).
- `verify_search_index(conn) -> dict` (deep: `integrity-check`, rowid-set diff both ways, token-instance diff vs temp shadow index, per-translation indexed counts). Returns `{"ok": bool, "errors": [...], ...}`.
- CLI: `python -m retrieval.schema init|rebuild|status|verify`.

Schema: external-content FTS5 over `verses(id, text)`, `tokenize='unicode61 remove_diacritics 2'`, triggers `verses_fts_ai/ad/au`. `ensure` creates and rebuilds when counts differ; `rebuild=True` always rebuilds.

Tests: initial index build; insert/update/delete trigger sync; quick status vs deep verify distinction (tamper by dropping update trigger and changing text: counts match, deep fails); phantom/missing row detection; full rebuild from dropped table; translation-scoped counts.

- [ ] Tests fail first.
- [ ] Implement migration/status/verify/rebuild.
- [ ] Run `python test_retrieval_schema.py`.

### Task 4: Lookup and context

**Files:** Create `retrieval/repository.py`, add API functions in `retrieval/__init__.py`; test `test_retrieval.py`.

**Interfaces:**
- `connect(db_path=DB_PATH) -> sqlite3.Connection` (Row factory, foreign keys).
- `resolve_translation(conn, abbreviation) -> Translation`.
- `lookup_reference(reference, translation="WEBP", db_path=DB_PATH) -> Passage`.
- `get_passage_context(reference, before=2, after=2, translation="WEBP", db_path=DB_PATH) -> PassageContext`.

Behavior: parameterized queries; canonical order; exact DB text; full metadata; range length must match requested span; note-only preserved; context only within the same chapter, clamped, matched separate; negative/non-int windows raise `InvalidArgumentError`.

- [ ] Tests fail first.
- [ ] Implement repository/API.
- [ ] Run `python test_retrieval.py` (lookup/context portions).

### Task 5: Search

**Files:** Create `retrieval/search.py`, export `search_scripture` in `retrieval/__init__.py`; extend `test_retrieval.py`.

**Interfaces:**
- `compile_fts_query(query) -> str`.
- `search_scripture(query, limit=10, translation="WEBP", db_path=DB_PATH) -> list[SearchResult]`.

Behavior: bare chunks AND; quoted chunks exact phrase; punctuation neutralized; unclosed quote treated as phrase to end; no FTS operators pass through; empty/punctuation-only raises `InvalidQueryError`; limit 1–100; BM25 ascending then canonical order; `v.translation_id = ?`; `v.text <> ''`; joins by `verses_fts.rowid = verses.id`; missing index raises `SearchIndexError`.

- [ ] Tests fail first (keyword, phrase, rank, limits, malformed, injection, note-only exclusion, second-translation isolation).
- [ ] Implement.
- [ ] Run `python test_retrieval.py`.

### Task 6: CLI, docs, verification

**Files:** Create `retrieval_cli.py`, `docs/retrieval-architecture.md`, `docs/retrieval-validation-report.md`.

**Interfaces:** `lookup`, `search`, `context`, `index` subcommands; `--json`, `--db`, `--translation`, `--limit`, `--before`, `--after`.

- [ ] Implement CLI and UTF-8-safe output.
- [ ] Run full test suite on temp DBs.
- [ ] Apply migration to a temp copy, verify, then apply additively to `data/discern.db`.
- [ ] Run `status` + `verify` on production DB.
- [ ] Demonstrate lookup/search/context, capture outputs for validation report.
- [ ] Run existing ingestion regression tests.
- [ ] Write architecture and validation docs.
