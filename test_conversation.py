"""Tests for the local Scripture-grounded conversation slice."""

import unittest
from unittest import mock

from conversation import (
    InvalidModelResponseError,
    answer_question,
    build_prompt,
    validate_citations,
)
from retrieval.schema import ensure_retrieval_schema
from test_support import open_db, temporary_db


class ConversationTests(unittest.TestCase):
    def setUp(self):
        # Keep tests offline: the model crisis check always says "none" here.
        patcher = mock.patch("conversation.ModelCrisisClassifier", return_value=lambda q: "none")
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def generator(response):
        return lambda prompt: response

    @staticmethod
    def prepare_db(path):
        conn = open_db(path)
        try:
            ensure_retrieval_schema(conn)
            conn.execute("DROP TABLE IF EXISTS verse_embeddings")  # keep tests lexical and offline
            conn.execute("DROP TABLE IF EXISTS passage_embeddings")
            conn.commit()
        finally:
            conn.close()

    def test_answer_includes_retrieved_citations(self):
        with temporary_db() as db_path:
            self.prepare_db(db_path)
            result = answer_question(
                "forgive trespasses",
                db_path=db_path,
                generator=self.generator({"answer": "Forgiveness is encouraged. [E1]", "citations": ["E1"]}),
            )
        self.assertEqual(result.answer, "Forgiveness is encouraged. [E1]")
        self.assertEqual({citation.evidence_id for citation in result.citations}, {"E1"})
        self.assertTrue(all(citation.reference for citation in result.citations))
        self.assertFalse(result.to_dict()["semantic_grounding_verified"])

    def test_prompt_contains_question_evidence_and_guardrails(self):
        prompt = build_prompt("How do I forgive?", [("E1", "Matthew 6:14", "For if you forgive men their trespasses...")])
        self.assertIn("How do I forgive?", prompt)
        self.assertIn("[E1] Matthew 6:14", prompt)
        self.assertIn("Do not invent", prompt)
        self.assertIn("interpretation", prompt.lower())

    def test_unknown_citation_id_is_rejected(self):
        with self.assertRaisesRegex(InvalidModelResponseError, "unknown evidence"):
            validate_citations({"answer": "See [E9]", "citations": ["E9"]}, {"E1": "John 3:16"})

    def test_model_must_cite_at_least_one_evidence_item(self):
        with self.assertRaisesRegex(InvalidModelResponseError, "at least one"):
            validate_citations({"answer": "Be kind.", "citations": []}, {"E1": "Matthew 6:14"})

    def test_invalid_citations_are_retried_once(self):
        replies = [{"answer": "See [E99].", "citations": ["E99"]},
                   {"answer": "Forgive. [E1]", "citations": ["E1"]}]
        calls = []
        def generator(prompt):
            calls.append(prompt)
            return replies[len(calls) - 1]
        with temporary_db() as db_path:
            self.prepare_db(db_path)
            result = answer_question("forgive trespasses", db_path=db_path, generator=generator)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result.answer, "Forgive. [E1]")

    def test_invalid_citations_twice_raise(self):
        bad = {"answer": "See [E99].", "citations": ["E99"]}
        calls = []
        with temporary_db() as db_path:
            self.prepare_db(db_path)
            with self.assertRaises(InvalidModelResponseError):
                answer_question("forgive trespasses", db_path=db_path,
                                generator=lambda prompt: calls.append(prompt) or bad)
        self.assertEqual(len(calls), 2)

    def test_bracketed_citation_ids_are_accepted(self):
        cited = validate_citations({"answer": "See [E1].", "citations": ["[E1]"]}, {"E1": "Matthew 6:14"})
        self.assertEqual(cited, ("Matthew 6:14",))

    def test_model_decline_hides_uncited_text(self):
        from conversation import NoEvidenceError
        with temporary_db() as db_path:
            self.prepare_db(db_path)
            with self.assertRaisesRegex(NoEvidenceError, "couldn't find a passage"):
                answer_question("forgive trespasses", db_path=db_path,
                                generator=self.generator({"answer": "Earthquakes happen.", "citations": []}))

    def test_no_retrieval_does_not_call_model(self):
        called = []
        with temporary_db() as db_path:
            self.prepare_db(db_path)
            from conversation import NoEvidenceError
            with self.assertRaises(NoEvidenceError):
                answer_question("xyzzyquux", db_path=db_path, generator=lambda prompt: called.append(prompt))
        self.assertEqual(called, [])

    def test_inline_markers_win_over_listed_ids(self):
        evidence = {"E1": "Matthew 6:14", "E2": "Mark 11:25", "E3": "Luke 6:37"}
        # Model dumped every ID in the list but only relied on E2 in the text.
        cited = validate_citations({"answer": "See [E2].", "citations": ["E1", "E2", "E3"]}, evidence)
        self.assertEqual(cited, ("Mark 11:25",))

    def test_unmarked_citation_dump_is_capped(self):
        evidence = {f"E{i}": f"Verse {i}" for i in range(1, 16)}
        cited = validate_citations({"answer": "No markers.", "citations": list(evidence)}, evidence)
        self.assertEqual(len(cited), 4)

    def test_combined_markers_count_and_are_split(self):
        from conversation import _split_markers
        evidence = {"E1": "Psalms 119:25", "E2": "Psalms 119:26", "E3": "Psalms 119:27"}
        cited = validate_citations({"answer": "Revive me [E1]. Teach me [E2, E3].", "citations": []}, evidence)
        self.assertEqual(cited, ("Psalms 119:25", "Psalms 119:26", "Psalms 119:27"))
        self.assertEqual(_split_markers("Teach me [E2, E3]."), "Teach me [E2][E3].")
        self.assertEqual(_split_markers("Birds [E1-E3] and [E5–E5]."), "Birds [E1][E2][E3] and [E5].")
        cited = validate_citations({"answer": "All [E1-E3].", "citations": []}, evidence)
        self.assertEqual(len(cited), 3)

    def test_invented_ids_are_dropped_and_garbled_ids_cleaned(self):
        evidence = {"E1": "Matthew 6:14", "E15": "Luke 6:37"}
        cited = validate_citations({"answer": "No markers.", "citations": ["[E99]", 'E15"', "E1"]}, evidence)
        self.assertEqual(cited, ("Luke 6:37", "Matthew 6:14"))

    def test_natural_language_question_retrieves_related_passage(self):
        with temporary_db() as db_path:
            self.prepare_db(db_path)
            captured = []
            def generate(prompt):
                captured.append(prompt)
                return {"answer": "Forgiveness is discussed. [E1]", "citations": ["E1"]}
            answer_question(
                "I'm having trouble forgiving someone who hurt me",
                db_path=db_path,
                generator=generate,
            )
        self.assertIn("Matthew 6:14", captured[0])

    def test_ollama_error_is_exposed_without_fallback(self):
        from conversation import OllamaGenerator, ModelUnavailableError
        generator = OllamaGenerator(model="missing-model", endpoint="http://127.0.0.1:1")
        with self.assertRaises(ModelUnavailableError):
            generator("test prompt")


if __name__ == "__main__":
    unittest.main(verbosity=2)
