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


if __name__ == "__main__":
    unittest.main()
