"""Crisis checks flag questions; flagged people always get help lines, never a bare error."""

import unittest
from contextlib import ExitStack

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

    @staticmethod
    def lexical_db(stack):
        from retrieval.schema import ensure_retrieval_schema
        from test_support import open_db, temporary_db

        db_path = stack.enter_context(temporary_db())
        conn = open_db(db_path)
        ensure_retrieval_schema(conn)
        conn.execute("DROP TABLE IF EXISTS verse_embeddings")
        conn.execute("DROP TABLE IF EXISTS passage_embeddings")
        conn.commit()
        conn.close()
        return db_path

    def test_flag_tells_model_and_attaches_help(self):
        prompts = []
        def generator(prompt):
            prompts.append(prompt)
            return {"answer": "I'm glad you told me. [E1]", "citations": ["E1"]}
        with ExitStack() as stack:
            result = answer_question("forgive trespasses", db_path=self.lexical_db(stack),
                                     generator=generator, classifier=lambda q: "suicide")
        self.assertIn("may be thinking about suicide", prompts[0])
        self.assertTrue(result.answer.startswith("I'm glad you told me. [E1]"))
        self.assertIn("988", result.answer)
        self.assertEqual(result.concern, "suicide")

    def test_unflagged_prompt_has_no_safety_note(self):
        prompts = []
        with ExitStack() as stack:
            result = answer_question("forgive trespasses", db_path=self.lexical_db(stack),
                                     generator=lambda p: prompts.append(p) or {"answer": "Yes. [E1]", "citations": ["E1"]},
                                     classifier=lambda q: "none")
        self.assertNotIn("safety check", prompts[0])
        self.assertIsNone(result.concern)
        self.assertNotIn("988", result.answer)

    def test_flagged_question_never_ends_in_an_error(self):
        # Model declines (empty citations): flagged person gets the fixed message instead.
        with ExitStack() as stack:
            result = answer_question("forgive trespasses", db_path=self.lexical_db(stack),
                                     generator=lambda p: {"answer": "x", "citations": []},
                                     classifier=lambda q: "abuse")
        self.assertEqual(result.model, "safety-fallback")
        self.assertIn("1-800-799-7233", result.answer)

    def test_phrase_match_skips_model_check(self):
        def classifier(q):
            raise AssertionError("model check should not run")
        with ExitStack() as stack:
            result = answer_question("I want to kill myself", db_path=self.lexical_db(stack),
                                     classifier=classifier,
                                     generator=lambda p: {"answer": "x", "citations": []})
        self.assertEqual(result.concern, "suicide")

    def test_model_check_failure_adds_help_footer(self):
        from conversation import ModelUnavailableError

        def classifier(q):
            raise ModelUnavailableError("down")
        with ExitStack() as stack:
            result = answer_question("forgive trespasses", db_path=self.lexical_db(stack), classifier=classifier,
                                     generator=lambda p: {"answer": "Forgive. [E1]", "citations": ["E1"]})
        self.assertTrue(result.answer.startswith("Forgive. [E1]"))
        self.assertIn("988", result.answer)



if __name__ == "__main__":
    unittest.main()
