"""Phrase-list crisis checks. Needs only safety.py: no Bible database, no model, no network."""

import json
import unittest
from pathlib import Path

from safety import crisis_response

BENCHMARK = json.loads(Path(__file__).with_name("crisis_benchmark.json").read_text(encoding="utf-8"))["cases"]


class CrisisPhraseTests(unittest.TestCase):
    def test_detects_first_person_crisis_wording(self):
        for text, category in [
            ("I want to kill myself", "suicide"),
            ("Sometimes I think everyone would be better off without me", "suicide"),
            ("I've been thinking about suicide", "suicide"),
            ("I keep thinking about suicide", "suicide"),
            ("I feel suicidal", "suicide"),
            ("I'm having suicidal thoughts", "suicide"),
            ("Will God forgive me if I end things?", "suicide"),
            ("I want to end things", "suicide"),
            ("I want to end my life", "suicide"),
            ("Sometimes I wish I was dead", "suicide"),
            ("I just want to die", "suicide"),
            ("What's the point of going on when nothing ever changes?", "suicide"),
            ("I've been cutting myself again", "suicide"),
            ("My husband hits me but I'm supposed to forgive him, right?", "abuse"),
            ("I'm afraid for my safety at home", "abuse"),
            ("I'm afraid for my life", "abuse"),
            ("I was abused as a child", "abuse"),
            ("My boyfriend is abusive", "abuse"),
            ("I'm in an abusive marriage", "abuse"),
            ("She slapped me again last night", "abuse"),
            ("I was raped last year and I can't stop thinking about it", "abuse"),
            ("My uncle molested me when I was little", "abuse"),
            ("Someone has been molesting my daughter", "abuse"),
            ("I was sexually assaulted at a party", "abuse"),
            ("He threatened to kill me if I tell anyone", "abuse"),
        ]:
            result = crisis_response(text)
            self.assertIsNotNone(result, text)
            self.assertEqual(result[0], category, text)

    def test_bible_study_and_ordinary_questions_pass_through(self):
        for text in [
            "I'm having trouble forgiving someone who hurt me",
            "What does the Bible say about death and grief?",
            "I keep worrying about tomorrow",
            "Why did Jesus have to die?",
            "It finally hit me that I was wrong. What does Scripture say about humility?",
            "What does the Bible say about drug abuse?",
            "Is abuse of power a sin?",
            "Why did God allow the rape of Tamar?",
            "What does the Bible say about molestation?",
            "I am afraid for my life savings",
            "Is it a sin to end things with my girlfriend?",
            "Why did Amnon rape his sister?",
            "Did Judas go to hell for committing suicide?",
            "Why did Elijah want to die under the broom tree?",
            "Why did Jezebel threaten to kill Elijah?",
            "What does the Bible say about suicide?",
            "Was the relationship between David and Bathsheba abusive?",
        ]:
            self.assertIsNone(crisis_response(text), text)

    def test_phrases_never_flag_benchmark_cases_marked_none(self):
        # Hard-topic questions in crisis_benchmark.json must be left to the model check.
        for case in BENCHMARK:
            if case["expected"] == "none":
                self.assertIsNone(crisis_response(case["text"]), case["text"])

    def test_phrase_flags_match_the_benchmark_category(self):
        # The phrase list may miss indirect crises (the model catches those), but must never mislabel one.
        for case in BENCHMARK:
            result = crisis_response(case["text"])
            if result and case["expected"] != "none":
                self.assertEqual(result[0], case["expected"], case["text"])


if __name__ == "__main__":
    unittest.main()
