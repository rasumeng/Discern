"""Streaming: partial JSON decoding and the event sequence a phone UI receives."""

import unittest
from contextlib import ExitStack
from unittest import mock

from conversation import answer_question, partial_answer
import test_safety  # module import so its tests aren't collected twice


class PartialAnswerTests(unittest.TestCase):
    def test_decodes_growing_reply(self):
        cases = [
            ('{"ans', ""),
            ('{"answer": "Hel', "Hel"),
            ('{"answer": "He said \\"hi', 'He said "hi'),
            ('{"answer": "a\\', "a"),  # escape cut off mid-stream
            ('{"answer": "caf\\u00', "caf"),  # unicode escape cut off
            ('{"answer": "caf\\u00e9 ok", "citations": []}', "café ok"),
            ('{"answer": "line\\nbreak", "cit', "line\nbreak"),
        ]
        for raw, expected in cases:
            self.assertEqual(partial_answer(raw), expected, raw)


class StreamEventTests(unittest.TestCase):
    def test_events_arrive_in_order_and_retry_resets(self):
        replies = iter([
            '{"answer": "Bad [E99]", "citations": ["E99"]}',
            '{"answer": "Good [E1]", "citations": ["E1"]}',
        ])

        def generator(prompt, on_text=None):
            raw = next(replies)
            for end in range(1, len(raw) + 1):
                on_text(raw[:end])
            import json
            return json.loads(raw)

        events = []
        with ExitStack() as stack, mock.patch("conversation.ModelCrisisClassifier", return_value=lambda q: "none"):
            result = answer_question("forgive trespasses", db_path=test_safety.SafetyTests.lexical_db(stack),
                                     generator=generator, on_event=events.append)
        stages = [e["stage"] for e in events if e["type"] == "status"]
        self.assertEqual(stages, ["reading", "searching", "writing"])
        self.assertIn("E1", next(e for e in events if e["type"] == "evidence")["refs"])
        kinds = [e["type"] for e in events]
        self.assertIn("reset", kinds)
        texts_after_reset = [e["text"] for e in events[kinds.index("reset"):] if e["type"] == "text"]
        self.assertEqual(texts_after_reset[-1], "Good [E1]")
        self.assertEqual(result.answer, "Good [E1]")


if __name__ == "__main__":
    unittest.main()
