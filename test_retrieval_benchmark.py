"""Contract checks for the human-reviewed retrieval benchmark dataset."""

import json
import sqlite3
import unittest
from pathlib import Path

from evaluate_retrieval import _ndcg, _retrieve_expansion
from test_support import shared_db


BENCHMARK_PATH = Path(__file__).with_name("retrieval_benchmark.json")


class RetrievalBenchmarkDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.benchmark = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))

    def test_has_24_unique_question_records_and_expected_categories(self):
        questions = self.benchmark["questions"]
        self.assertEqual(len(questions), 24)
        self.assertEqual(len({item["id"] for item in questions}), 24)
        for category in ("control", "everyday", "synthesis", "contested", "abstention", "clarification"):
            self.assertTrue(any(item["category"] == category for item in questions), category)

    def test_questions_define_expected_behavior_and_relevance_labels(self):
        for item in self.benchmark["questions"]:
            with self.subTest(question_id=item["id"]):
                self.assertTrue(item["question"].strip())
                self.assertIn(item["expected_behavior"], {"retrieve", "abstain", "clarify"})
                self.assertIsInstance(item["relevant_verses"], list)
                self.assertTrue(item["rationale"].strip())
                if item["expected_behavior"] != "retrieve":
                    self.assertEqual(item["relevant_verses"], [])

    def test_relevant_verse_labels_resolve_against_the_pinned_database(self):
        repository = Path(__file__).parent
        database = repository / self.benchmark["corpus"]["database"]
        if not database.exists():
            self.skipTest("local Scripture database is unavailable")
        connection = sqlite3.connect(database)
        try:
            known = {
                f"{book} {chapter}:{verse}"
                for book, chapter, verse in connection.execute(
                    """SELECT b.name, v.chapter, v.verse FROM verses v
                       JOIN books b ON b.id = v.book_id WHERE v.translation_id =
                       (SELECT id FROM translations WHERE abbreviation = ?)""",
                    (self.benchmark["corpus"]["translation"],),
                )
            }
        finally:
            connection.close()
        missing = {
            reference
            for question in self.benchmark["questions"]
            for reference in question["relevant_verses"]
            if reference not in known
        }
        self.assertEqual(missing, set())

    def test_ndcg_rewards_relevant_results_at_the_top(self):
        self.assertGreater(_ndcg([3, 0], 2), _ndcg([0, 3], 2))
        self.assertEqual(_ndcg([0, 0], 2), 0.0)

    def test_no_results_are_not_counted_as_correct_abstention(self):
        from evaluate_retrieval import _evaluate_question

        item = {"id": "A1", "category": "abstention", "expected_behavior": "abstain",
                "relevant_verses": [], "rationale": "no evidence"}
        result = _evaluate_question(item, [], 4)
        self.assertFalse(result["outcome_correct"])

    def test_benchmark_runner_scores_real_fts_results(self):
        benchmark = {
            "benchmark_id": "test",
            "corpus": {"translation": "WEBP"},
            "questions": [{
                "id": "T1", "category": "control",
                "question": "love your enemies", "expected_behavior": "retrieve",
                "relevant_verses": ["Matthew 5:44", "Luke 6:27"], "rationale": "test",
            }],
        }
        from evaluate_retrieval import evaluate

        report = evaluate(benchmark, db_path=shared_db(), system="fts", k=10)
        result = report["questions"][0]
        self.assertEqual(report["aggregate"]["questions_scored"], 1)
        self.assertIsNotNone(result["first_relevant_rank"])
        self.assertGreater(result["ndcg_at_k"], 0.0)

    def test_labels_are_reviewable_without_local_database(self):
        self.assertEqual(len(self.benchmark["corpus"]["snapshot_sha256"]), 64)
        self.assertIn("Draft labels are provisional", self.benchmark["labeling"]["guidance"])

    def test_expanded_evidence_deduplicates_neighboring_verses(self):
        results = _retrieve_expansion(
            "forgive trespasses", limit=12,
            translation="WEBP", db_path=shared_db(),
        )
        references = [result.reference for result in results]
        self.assertEqual(len(references), len(set(references)))


if __name__ == "__main__":
    unittest.main(verbosity=2)