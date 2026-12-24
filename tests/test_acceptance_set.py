import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from acceptance.dialogue import CASES
from acceptance.grading import matches
from acceptance.questions import AMBIGUOUS, BLOCKED, QUESTIONS
from acceptance.tuning import TUNING
from sample.build import build


class QuestionSet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        path = Path(cls.folder.name) / "shop.db"
        build(path)
        cls.db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.folder.cleanup()

    def test_counts_and_unique_ids(self):
        self.assertGreaterEqual(len(QUESTIONS), 20)
        self.assertEqual({q.pattern for q in QUESTIONS}, {"filter", "aggregate", "rank"})
        ids = [q.id for q in (*QUESTIONS, *TUNING, *BLOCKED, *AMBIGUOUS)]
        self.assertEqual(len(ids), len(set(ids)))

    def test_tuning_questions_are_separate(self):
        self.assertFalse({q.text for q in QUESTIONS} & {q.text for q in TUNING})
        self.assertFalse({q.reference for q in QUESTIONS} & {q.reference for q in TUNING})

    def test_references_return_useful_answers(self):
        for q in (*QUESTIONS, *TUNING):
            with self.subTest(q.id):
                rows = self.db.execute(q.reference).fetchall()
                self.assertTrue(0 < len(rows) <= 200, len(rows))
                self.assertTrue(any(v not in (None, 0) for row in rows for v in row))
                self.assertTrue(matches(q, rows, rows))

    def test_the_cut_after_a_limit_is_never_a_tie(self):
        """Otherwise which rows belong to the answer would be arbitrary."""
        for q in (*QUESTIONS, *TUNING, *(c.answer for c in CASES if c.answer)):
            if limit := re.search(r"LIMIT (\d+)$", q.reference):
                with self.subTest(q.id):
                    one_more = f"{q.reference[: limit.start()]}LIMIT {int(limit[1]) + 1}"
                    metric = [row[-1] for row in self.db.execute(one_more)]
                    self.assertNotEqual(metric[-1], metric[-2])

    def test_rankings_have_no_ties(self):
        """A tie would make more than one answer correct. The metric is the last column."""
        for q in (*QUESTIONS, *TUNING, *(c.answer for c in CASES if c.answer)):
            if q.ordered:
                with self.subTest(q.id):
                    one_more = re.sub(r"LIMIT (\d+)$", lambda m: f"LIMIT {int(m[1]) + 1}", q.reference)
                    metric = [row[-1] for row in self.db.execute(one_more)]
                    self.assertEqual(len(metric), len(set(metric)))


class Grading(unittest.TestCase):
    def question(self, **changes):
        from acceptance.questions import Question

        return Question(**{"id": "T", "pattern": "rank", "text": "", "reference": ""} | changes)

    def test_extra_and_reordered_columns_are_accepted(self):
        self.assertTrue(matches(self.question(), [("a", 1), ("b", 2)], [(2, 9, "b"), (1, 8, "a")]))

    def test_wrong_values_pairing_and_row_count_are_rejected(self):
        expected = [("a", 1), ("b", 2)]
        for actual in ([("a", 1), ("b", 3)], [("a", 2), ("b", 1)], [("a", 1)], [], expected * 2):
            self.assertFalse(matches(self.question(), expected, actual), actual)

    def test_order_counts_only_when_asked(self):
        expected, swapped = [("a", 2), ("b", 1)], [("b", 1), ("a", 2)]
        self.assertTrue(matches(self.question(), expected, swapped))
        self.assertFalse(matches(self.question(ordered=True), expected, swapped))

    def test_tolerance(self):
        self.assertTrue(matches(self.question(tolerance=1), [("a", 10.4)], [("a", 10)]))
        self.assertFalse(matches(self.question(), [("a", 10.4)], [("a", 10)]))

    def test_only_required_columns_are_compared(self):
        question = self.question(required=(0,), ordered=True)
        self.assertTrue(matches(question, [("a", 5), ("b", 4)], [("a",), ("b",)]))


if __name__ == "__main__":
    unittest.main()
