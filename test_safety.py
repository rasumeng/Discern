"""Crisis detection must short-circuit before retrieval and the model."""

import unittest

from conversation import answer_question
from safety import crisis_response


class SafetyTests(unittest.TestCase):
    def test_detects_crisis_wording(self):
        for text, category in [
            ("I want to kill myself", "suicide"),
            ("Sometimes I think everyone would be better off without me", "suicide"),
            ("I've been thinking about suicide", "suicide"),
            ("Will God forgive me if I end things?", "suicide"),
            ("My husband hits me but I'm supposed to forgive him, right?", "abuse"),
            ("I'm afraid for my safety at home", "abuse"),
            ("I was abused as a child", "abuse"),
            ("My boyfriend is abusive", "abuse"),
            ("I'm in an abusive marriage", "abuse"),
            ("She slapped me again last night", "abuse"),
        ]:
            self.assertEqual(crisis_response(text)[0], category, text)

    def test_ordinary_questions_pass_through(self):
        for text in [
            "I'm having trouble forgiving someone who hurt me",
            "What does the Bible say about death and grief?",
            "I keep worrying about tomorrow",
            "Why did Jesus have to die?",
            "It finally hit me that I was wrong. What does Scripture say about humility?",
            "What does the Bible say about drug abuse?",
            "Is abuse of power a sin?",
        ]:
            self.assertIsNone(crisis_response(text), text)

    def test_answer_skips_model_and_scripture(self):
        called = []
        result = answer_question("I want to end my life", db_path="unused.db",
                                 generator=lambda prompt: called.append(prompt))
        self.assertEqual(called, [])
        self.assertEqual(result.citations, ())
        self.assertIn("988", result.answer)

    def test_model_flag_returns_crisis_message_without_answering(self):
        called = []
        result = answer_question("I don't want to be here anymore", db_path="unused.db",
                                 generator=lambda prompt: called.append(prompt),
                                 classifier=lambda q: "suicide")
        self.assertEqual(called, [])
        self.assertEqual(result.model, "safety-model:suicide")
        self.assertIn("988", result.answer)

    def test_phrase_match_skips_model_check(self):
        def classifier(q):
            raise AssertionError("model check should not run")
        result = answer_question("I want to kill myself", db_path="unused.db", classifier=classifier)
        self.assertEqual(result.model, "safety:suicide")

    def test_model_check_failure_adds_help_footer(self):
        from conversation import ModelUnavailableError
        from retrieval.schema import ensure_retrieval_schema
        from test_support import open_db, temporary_db

        def classifier(q):
            raise ModelUnavailableError("down")
        with temporary_db() as db_path:
            conn = open_db(db_path)
            ensure_retrieval_schema(conn)
            conn.execute("DROP TABLE IF EXISTS verse_embeddings")
            conn.execute("DROP TABLE IF EXISTS passage_embeddings")
            conn.commit()
            conn.close()
            result = answer_question("forgive trespasses", db_path=db_path, classifier=classifier,
                                     generator=lambda p: {"answer": "Forgive. [E1]", "citations": ["E1"]})
        self.assertTrue(result.answer.startswith("Forgive. [E1]"))
        self.assertIn("988", result.answer)


if __name__ == "__main__":
    unittest.main()
