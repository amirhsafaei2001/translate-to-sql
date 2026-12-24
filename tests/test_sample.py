import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from sample.build import build


class SampleDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.path = Path(cls.folder.name) / "shop.db"
        build(cls.path)
        cls.db = sqlite3.connect(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.folder.cleanup()

    def one(self, sql):
        return self.db.execute(sql).fetchone()[0]

    def test_two_builds_are_identical(self):
        second = Path(self.folder.name) / "second.db"
        build(second)
        digests = {hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.path, second)}
        self.assertEqual(len(digests), 1)

    def test_rebuild_replaces_a_changed_file(self):
        target = Path(self.folder.name) / "changed.db"
        build(target)
        with closing(sqlite3.connect(target)) as db, db:
            db.execute("DELETE FROM order_items")
        build(target)
        self.assertEqual(target.read_bytes(), self.path.read_bytes())

    def test_integrity_and_foreign_keys(self):
        self.assertEqual(self.one("PRAGMA integrity_check"), "ok")
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_order_totals_match_their_items(self):
        wrong = self.one(
            """SELECT count(*) FROM orders o WHERE total_amount IS NOT
               (SELECT sum(quantity * unit_price) FROM order_items WHERE order_id = o.id)"""
        )
        self.assertEqual(wrong, 0)

    def test_no_order_precedes_registration(self):
        self.assertEqual(
            self.one(
                """SELECT count(*) FROM orders o JOIN customers c ON c.id = o.customer_id
                   WHERE o.order_date < c.registered_on"""
            ),
            0,
        )

    def test_names_are_unique(self):
        for table, column in (("customers", "full_name"), ("products", "name")):
            self.assertEqual(
                self.one(f"SELECT count(*) - count(DISTINCT {column}) FROM {table}"), 0
            )


if __name__ == "__main__":
    unittest.main()
