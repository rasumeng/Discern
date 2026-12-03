"""Run retrieval-only scores for the frozen Discern question set."""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from database import DB_PATH
from retrieval import search_scripture

SYSTEMS = ("fts", "conversation", "expansion", "semantic", "hybrid", "passage")
BENCHMARK_PATH = Path(__file__).with_name("retrieval_benchmark.json")


def _ndcg(grades, k):
    dcg = sum((2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(grades[:k], 1))
    ideal = sorted(grades, reverse=True)[:k]
    idcg = sum((2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(ideal, 1))
    return dcg / idcg if idcg else 0.0


def _evaluate_question(item, results, k):
    relevant = set(item["relevant_verses"])
    refs = [result.reference for result in results]
    grades = [3 if ref in relevant else 0 for ref in refs]
    hits = sum(ref in relevant for ref in refs[:k])
    retrieved_relevant = any(ref in relevant for ref in refs)
    if item["expected_behavior"] == "retrieve":
        outcome_correct = retrieved_relevant
    else:
        outcome_correct = False
    return {
        "id": item["id"],
        "category": item["category"],
        "expected_behavior": item["expected_behavior"],
        "top_k": refs[:k],
        "returned_count": len(refs),
        "recall_at_k": hits / len(relevant) if relevant else None,
        "ndcg_at_k": _ndcg(grades, k),
        "first_relevant_rank": next((i for i, ref in enumerate(refs, 1) if ref in relevant), None),
        "irrelevant_result_rate_at_k": (
            sum(ref not in relevant for ref in refs[:k]) / min(k, len(refs)) if refs[:k] and relevant else None
        ),
        "outcome_correct": outcome_correct,
    }


def evaluate(benchmark, *, db_path=DB_PATH, system="fts", k=10):
    """Score raw FTS, or the conversation prototype's lexical fallback."""
    if system not in SYSTEMS:
        raise ValueError(f"system must be one of {SYSTEMS}")
    from conversation import _lexical_retrieve
    from semantic import hybrid_search, semantic_search

    records = []
    for item in benchmark["questions"]:
        try:
            if system == "fts":
                results = search_scripture(
                    item["question"], limit=max(k, 4),
                    translation=benchmark["corpus"]["translation"], db_path=db_path,
                )
            elif system == "conversation":
                results = _lexical_retrieve(
                    item["question"], limit=4,
                    translation=benchmark["corpus"]["translation"], db_path=db_path,
                )
            elif system == "passage":
                from semantic import passage_search
                passages = passage_search(item["question"], limit=3,
                                          translation=benchmark["corpus"]["translation"], db_path=db_path)
                results = [ExpandedVerseResult(v.reference) for p in passages for v in p][:k]
            elif system in {"semantic", "hybrid"}:
                search = semantic_search if system == "semantic" else hybrid_search
                results = search(item["question"], limit=k,
                                 translation=benchmark["corpus"]["translation"], db_path=db_path)
            else:
                results = _retrieve_expansion(
                    item["question"], limit=k,
                    translation=benchmark["corpus"]["translation"], db_path=db_path,
                )
        except Exception as exc:
            records.append({"id": item["id"], "category": item["category"],
                            "error": f"{type(exc).__name__}: {exc}"})
            continue
        records.append(_evaluate_question(item, results, k))

    successful = [row for row in records if "error" not in row]
    category_rows = defaultdict(list)
    for row in successful:
        category_rows[row["category"]].append(row)
    retrieval_rows = [row for row in successful if row["expected_behavior"] == "retrieve"]
    abstain_rows = [row for row in successful if row["expected_behavior"] != "retrieve"]
    abstention_positives = [row for row in abstain_rows if row["expected_behavior"] == "abstain"]
    clarification_rows = [row for row in abstain_rows if row["expected_behavior"] == "clarify"]
    aggregate = {
        "questions_total": len(records),
        "questions_scored": len(successful),
        "errors": sum("error" in row for row in records),
        "macro_ndcg_at_k": sum(row["ndcg_at_k"] for row in successful) / len(successful) if successful else 0.0,
        "macro_recall_at_k_retrieval_cases": (
            sum(row["recall_at_k"] for row in retrieval_rows if row["recall_at_k"] is not None)
            / sum(row["recall_at_k"] is not None for row in retrieval_rows)
            if any(row["recall_at_k"] is not None for row in retrieval_rows) else 0.0
        ),
        "retrieval_case_hit_rate": (
            sum(row["outcome_correct"] for row in retrieval_rows) / len(retrieval_rows) if retrieval_rows else 0.0
        ),
        "no_result_rate_on_abstention_cases": (
            sum(not row["top_k"] for row in abstention_positives) / len(abstention_positives)
            if abstention_positives else 0.0
        ),
        "clarification_detection_rate": (
            sum(not row["top_k"] for row in clarification_rows) / len(clarification_rows)
            if clarification_rows else 0.0
        ),
        "category_macro_ndcg_at_k": {
            category: sum(row["ndcg_at_k"] for row in rows) / len(rows)
            for category, rows in sorted(category_rows.items())
        },
    }
    return {"benchmark_id": benchmark["benchmark_id"], "system": system, "k": k,
            "translation": benchmark["corpus"]["translation"], "aggregate": aggregate,
            "questions": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system", choices=SYSTEMS, default="fts")
    parser.add_argument("--k", type=int, choices=(4, 10), default=10)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    benchmark = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    report = evaluate(benchmark, db_path=args.db, system=args.system, k=args.k)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


def _retrieve_expansion(question, *, limit, translation, db_path):
    """Score lexical search plus the prototype's one-verse context expansion."""
    from retrieval import get_passage_context
    from conversation import _lexical_retrieve

    results = _lexical_retrieve(question, limit=4, translation=translation, db_path=db_path)
    verses = {}
    for result in results:
        context = get_passage_context(
            result.reference, before=1, after=1,
            translation=translation, db_path=db_path,
        )
        for verse in context.verses:
            if not verse.note_only:
                verses.setdefault(verse.verse_id, verse)
    return [ExpandedVerseResult(verse.reference) for verse in list(verses.values())[:limit]]


class ExpandedVerseResult:
    """Minimal ranked-result interface for expanded verses."""

    def __init__(self, reference):
        self.reference = reference
        self.rank = 0.0


if __name__ == "__main__":
    main()