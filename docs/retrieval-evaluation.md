# Retrieval quality baseline

## Goal and scope

This diagnostic evaluates Scripture retrieval independently of model generation. It compares the public FTS5 API, the current conversation lexical fallback, and lexical retrieval with its existing one-verse context expansion. It does not evaluate generated answers, theological correctness, or model/device suitability. There is no vector index or embedding baseline yet.

## Dataset

`retrieval_benchmark.json` contains 24 draft cases: 4 controls, 8 everyday paraphrases, 4 synthesis questions, 4 contested topics, 3 abstention cases, and 1 clarification case. Labels include expected relevant references and a rationale. The corpus is WEBP, 31,103 verses, with SHA-256 `667ca894b64107ba55df8cc84645a3832ec0266595a1bcf79634dd08f3177c5b` for the local database used in the initial run.

**Important:** The relevance labels are provisional, authored as a starting point, and have not received independent human review. The numeric scores below are therefore pipeline diagnostics, not trustworthy relevance judgments or acceptance thresholds. Have two reviewers inspect and reconcile labels (especially contested passages and acceptable alternatives) before using scores to decide whether embeddings help.

## Run

```powershell
.venv\Scripts\python.exe test_retrieval_benchmark.py
.venv\Scripts\python.exe evaluate_retrieval.py --system fts --k 10 --output retrieval-results-fts.json
.venv\Scripts\python.exe evaluate_retrieval.py --system conversation --k 4 --output retrieval-results-conversation.json
.venv\Scripts\python.exe evaluate_retrieval.py --system expansion --k 10 --output retrieval-results-expansion.json
```

`fts` evaluates `search_scripture` directly. `conversation` evaluates the existing strict-AND-then-single-term fallback (four initial hits). `expansion` evaluates the same fallback plus the existing one-verse-before/after context, deduplicated, up to ten verses. The systems are intentionally kept separate: context expansion changes what the model sees, but is not itself ranked retrieval.

Metrics include binary nDCG@k, recall@k over the draft relevant-reference list, retrieval-case hit rate, per-category nDCG, result counts, and no-result rate for abstention/clarification cases. With no relevant labels, relevance metrics are `null` rather than calling every returned verse irrelevant. A zero retrieval result does **not** count as a correct abstention: retrieval alone cannot decide whether the question is actually unanswerable. Such decisions need a later, separately reviewed abstention evaluation.

## Initial local run (2026-11-13)

All 24 cases completed without runtime errors.

| System | Cutoff | Macro nDCG | Macro recall on 20 retrieval cases | Retrieval-case hit rate | No-result rate on 3 abstention cases | Clarification no-result rate |
|---|---:|---:|---:|---:|---:|---:|
| Raw FTS5 | 10 | 0.000 | 0.000 | 0/20 | 3/3 | 1/1 |
| Conversation fallback | 4 | 0.045 | 0.027 | 2/20 | 0/3 | 0/1 |
| Fallback + context expansion | 10 | 0.023 | 0.025 | 1/20 | 0/3 | 0/1 |

These numbers match the **draft** labels; they are not a claim that no FTS result was semantically useful. The retrieval fallback shows obvious failure modes on this set: it often ranks unrelated passages based on query words, and it returns passages even for the three intentionally out-of-scope questions and an underspecified question. Context expansion increases the candidate list, but does not solve the underlying selection problem and dilutes relevant evidence in this run.

Raw FTS's zero-hit outcome is consistent with its AND semantics: natural-language questions often contain words that do not all co-occur in one verse. It is not evidence that FTS is broken for its intended exact-word/phrase lookup use case.

## How to use this baseline

1. Independently review questions and passage labels; add plausible relevant alternatives and grades for direct, contextual, and irrelevant evidence. Keep denominational disagreement visible instead of adjudicating it in the labels.
2. Re-run and inspect per-question ranked verses/text, not just aggregate scores. Update the rubric and correct erroneous gold labels before comparing systems.
3. Once labels are frozen, compare an embedding or hybrid retriever against this exact corpus, translation, question set, and candidate/context budget. Keep model prompting and generation out of retrieval scores.
4. If vector retrieval is tried, record model/version, quantization/runtime if applicable, chunking, index settings, and fusion/reranking parameters. Use the same reviewed set for evaluation, but keep any tuning on a separate development subset to avoid test leakage.

The 24-case set is a small regression/diagnostic suite, not a statistically conclusive benchmark. It does not establish mobile performance, answer grounding, or whether the local model is safe to present to users.

## Semantic and hybrid retrieval (2026-12-03)

`semantic.py build` embeds every non-empty WEBP verse with local `nomic-embed-text:v1.5` (Ollama, `search_document:`/`search_query:` prefixes, reference prepended to text) into a `verse_embeddings` table. `semantic` ranks by cosine similarity (brute force, stdlib only). `hybrid` fuses semantic results with the lexical fallback by reciprocal-rank fusion (k=60). The conversation uses hybrid whenever the index exists.

| System | Cutoff | Macro nDCG | Macro recall on 20 retrieval cases | Retrieval-case hit rate |
|---|---:|---:|---:|---:|
| Semantic | 10 | 0.436 | 0.260 | 13/20 |
| Hybrid | 10 | 0.446 | 0.266 | 14/20 |

Same draft labels and caveats as above. Known gaps: semantic search always returns neighbours, so out-of-scope questions (R21–R24) still get verses — abstention needs a similarity floor or model-side refusal; a few short verses (e.g. Numbers 20:21, 1 Corinthians 15:46) recur as noise across unrelated queries.
