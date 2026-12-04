"""The phone API maps chat outcomes to clear JSON replies."""

import json
import unittest
from unittest import mock

import discern_server
from conversation import ConversationAnswer, ModelUnavailableError, NoEvidenceError


class ServerTests(unittest.TestCase):
    def ask(self, body, **patch):
        with mock.patch("discern_server.answer_question", **patch):
            return discern_server.handle_ask(body, "test-model")

    def test_answer(self):
        result = ConversationAnswer(question="q", answer="a [E1]", citations=(), model="m")
        status, payload = self.ask(b'{"question": "q"}', return_value=result)
        self.assertEqual((status, payload["kind"], payload["answer"]), (200, "answer", "a [E1]"))

    def test_crisis_is_labelled(self):
        result = ConversationAnswer(question="q", answer="help", citations=(), model="safety-fallback", concern="suicide")
        self.assertEqual(self.ask(b'{"question": "q"}', return_value=result)[1]["kind"], "crisis")

    def test_errors_map_to_kinds(self):
        self.assertEqual(self.ask(b'{"question": "q"}', side_effect=NoEvidenceError("none"))[1]["kind"], "no_answer")
        self.assertEqual(self.ask(b'{"question": "q"}', side_effect=ModelUnavailableError("x"))[0], 503)
        self.assertEqual(self.ask(b"not json")[0], 400)
        self.assertEqual(self.ask(b"[1]")[0], 400)


if __name__ == "__main__":
    unittest.main()
