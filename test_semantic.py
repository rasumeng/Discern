"""Semantic index and hybrid fusion, with a deterministic fake embedder."""

import unittest

from retrieval.schema import ensure_retrieval_schema
from semantic import build_index, has_index, hybrid_search, semantic_search
from test_support import open_db, temporary_db


def fake_embed(texts):
    # Two-dimensional "meaning": does the text mention forgiveness?
    return [[1.0, 0.0] if "forgive" in t.lower() else [0.0, 1.0] for t in texts]


class SemanticTests(unittest.TestCase):
    def test_build_then_search_ranks_by_similarity(self):
        with temporary_db() as db_path:
            conn = open_db(db_path)
            ensure_retrieval_schema(conn)
            conn.execute("DROP TABLE IF EXISTS verse_embeddings")
            conn.commit()
            conn.close()
            self.assertFalse(has_index(db_path))
            built = build_index(db_path, embed=fake_embed)
            self.assertGreater(built, 0)
            self.assertTrue(has_index(db_path))
            self.assertEqual(build_index(db_path, embed=fake_embed), 0)  # resumable: nothing left

            results = semantic_search("please forgive me", limit=3, db_path=db_path, embed=fake_embed)
            self.assertTrue(results)
            self.assertIn("forgive", results[0].verse.text.lower())

            fused = hybrid_search("forgive", limit=3, db_path=db_path, embed=fake_embed)
            self.assertLessEqual(len(fused), 3)
            self.assertEqual(len({r.verse.verse_id for r in fused}), len(fused))

    def test_windows_cover_every_verse(self):
        from semantic import PASSAGE_SIZE, _windows
        for count in (1, 5, 6, 7, 10, 31, 176):
            covered = {s + i for s in _windows(count) for i in range(PASSAGE_SIZE) if s + i < count}
            self.assertEqual(covered, set(range(count)), count)

    def test_passage_search_returns_contiguous_non_overlapping_passages(self):
        from semantic import build_passage_index, passage_search
        with temporary_db() as db_path:
            conn = open_db(db_path)
            ensure_retrieval_schema(conn)
            conn.execute("DROP TABLE IF EXISTS passage_embeddings")
            conn.commit()
            conn.close()
            self.assertGreater(build_passage_index(db_path, embed=fake_embed), 0)
            passages = passage_search("forgive", limit=3, db_path=db_path, embed=fake_embed)
        self.assertEqual(len(passages), 3)
        spans = set()
        for verses in passages:
            self.assertEqual(len({(v.book, v.chapter) for v in verses}), 1)  # chapter-bounded
            numbers = [v.verse for v in verses]
            self.assertEqual(numbers, sorted(numbers))
            ids = {v.verse_id for v in verses}
            self.assertFalse(ids & spans)
            spans |= ids
        self.assertTrue(any("forgive" in v.text.lower() for v in passages[0]))


if __name__ == "__main__":
    unittest.main()
