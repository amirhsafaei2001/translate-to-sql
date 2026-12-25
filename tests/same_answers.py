"""Recorded plans of a strong model, through the whole engine, compared with SQLite."""

import json
import sqlite3
import tempfile
from pathlib import Path

from acceptance.grading import matches
from acceptance.questions import QUESTIONS
from acceptance.questions2 import PERSIAN
from sample.build import build
from tests.test_language import FakeModel

REPORTS = Path(__file__).resolve().parent.parent / "reports"


def check_all(case, engine) -> None:
    """All 40 Persian questions of both acceptance sets must give the reference rows."""
    checked = 0
    with tempfile.TemporaryDirectory() as folder:
        source = sqlite3.connect(build(Path(folder) / "shop.db"))
        for name, questions in (("step-09", QUESTIONS), ("step-10", PERSIAN)):
            lines = (REPORTS / f"{name}-sonnet.jsonl").read_text(encoding="utf-8").splitlines()
            replies = {e["id"]: e["replies"] for e in map(json.loads, lines)}
            for question in questions:
                with case.subTest(question.id):
                    # Two plans name a yes/no column as SQLite stores it; the engine reads both.
                    engine.model = FakeModel(*replies[question.id], *replies[question.id])
                    proposal = engine.propose(question.text)
                    case.assertEqual(proposal.kind, "ready", proposal.message)
                    case.assertNotRegex(proposal.explanation.upper(), "TO_CHAR|CAST|DATE_FORMAT|DATE\\(")
                    rows = list(engine.run(proposal.sql, proposal.params).rows)
                    expected = source.execute(question.reference).fetchall()
                    case.assertTrue(matches(question, expected, rows), (proposal.sql, rows[:3], expected[:3]))
                    checked += 1
        source.close()
    case.assertEqual(checked, 40)
