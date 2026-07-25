import tempfile
import unittest
from pathlib import Path

from src.ragidx import build, connect, main, search, stats, tokenize


class TokenizeTest(unittest.TestCase):
    def test_lowercases_and_drops_stopwords(self):
        self.assertEqual(tokenize("The Webhook Payload"), ["webhook", "payload"])

    def test_splits_punctuation(self):
        self.assertEqual(tokenize("retry,retry;backoff"), ["retry", "retry", "backoff"])

    def test_drops_single_characters(self):
        self.assertEqual(tokenize("a b c d"), [])


class IndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "notes"
        self.root.mkdir()
        (self.root / "webhooks.md").write_text(
            "# Webhook retries\n\nRetry webhook payloads with backoff.\n", encoding="utf-8"
        )
        (self.root / "payloads.txt").write_text(
            "Payload signing and replay windows for webhook receivers.\n", encoding="utf-8"
        )
        (self.root / "ignored.bin").write_text("webhook", encoding="utf-8")
        self.conn = connect(Path(self.tmp.name) / "idx.db")
        self.count = build(self.conn, self.root)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_build_counts_text_notes_only(self):
        self.assertEqual(self.count, 2)
        self.assertEqual(stats(self.conn)["documents"], 2)

    def test_search_ranks_by_term_frequency(self):
        results = search(self.conn, "webhook", limit=3)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["title"], "Webhook retries")
        self.assertGreater(results[0]["score"], results[1]["score"])

    def test_search_without_terms_returns_empty(self):
        self.assertEqual(search(self.conn, "the and"), [])

    def test_rebuild_is_idempotent(self):
        build(self.conn, self.root)
        self.assertEqual(stats(self.conn)["documents"], 2)


class CliTest(unittest.TestCase):
    def test_build_stats_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "notes"
            root.mkdir()
            (root / "a.md").write_text("# Hooks\n\nwebhook delivery log\n", encoding="utf-8")
            db = Path(tmp) / "nested" / "idx.db"
            self.assertEqual(main(["build", str(root), "--db", str(db)]), 0)
            self.assertTrue(db.exists())
            self.assertEqual(main(["stats", "--db", str(db)]), 0)
            self.assertEqual(main(["search", "webhook", "--db", str(db), "--json"]), 0)
            self.assertEqual(main(["search", "missing", "--db", str(db)]), 1)
