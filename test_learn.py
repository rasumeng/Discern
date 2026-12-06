"""Learn mode explains hand-picked passages, with the same citation checks as Ask."""

import os
import unittest

import discern_server
from conversation import MAX_EVIDENCE
from database import DB_PATH
from learn import LESSONS, lesson_list, teach
from retrieval import lookup_reference
from test_support import open_db, temporary_db


class LearnTests(unittest.TestCase):
    def test_teach_uses_only_lesson_passages(self):
        prompts = []
        with temporary_db() as db_path:
            open_db(db_path).close()
            result = teach("forgiveness", 2, db_path=db_path,
                           generator=lambda p: prompts.append(p) or {"answer": "Be kind [E1].", "citations": ["E1"]})
        self.assertIn("Passage Ephesians 4:31", prompts[0])
        self.assertIn("Colossians 3:12", prompts[0])
        self.assertEqual(result.citations[0].reference, "Ephesians 4:31")

    def test_bad_lesson_or_step(self):
        for lesson, step in [("nope", 0), ("ruth", 9), ("ruth", "0")]:
            status, payload = discern_server.handle_learn(
                f'{{"lesson": "{lesson}", "step": {step!r}}}'.replace("'", '"').encode(), "m")
            self.assertEqual((status, payload["kind"]), (400, "bad_request"), (lesson, step))

    def test_menu_hides_references(self):
        self.assertNotIn("refs", str(lesson_list()))

    @unittest.skipUnless(os.path.exists(DB_PATH), "needs the full Bible database")
    def test_every_lesson_reference_resolves_and_fits(self):
        for lesson in LESSONS:
            for step in lesson["steps"]:
                verses = [v for ref in step["refs"] for v in lookup_reference(ref).verses if not v.note_only]
                self.assertTrue(0 < len(verses) <= MAX_EVIDENCE, step["title"])


if __name__ == "__main__":
    unittest.main()
