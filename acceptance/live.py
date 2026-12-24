"""Ask a real model through the real engine and record everything.

python -m acceptance.live ollama LOG [IDS]           the local model; resumes LOG
python -m acceptance.live prompt FILE                write the prompt for another model
python -m acceptance.live replay LOG ANSWERS         use answers given as JSON lines {id, answer}

Only development questions (tuning.py, dialogue.py) are used here.
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from acceptance.dialogue import CASES, Case  # noqa: E402
from acceptance.grading import matches  # noqa: E402
from acceptance.tuning import TUNING  # noqa: E402
from sample.build import DEFAULT_PATH  # noqa: E402
from translate_to_sql.engine import Engine  # noqa: E402
from translate_to_sql.language.model import OllamaModel  # noqa: E402
from translate_to_sql.language.prompt import user_message  # noqa: E402

ALL = (*(Case(q.id, q.text, "", ("ready",), q) for q in TUNING), *CASES)


class Recorder:
    """Passes calls on to a model and keeps the raw replies."""

    def __init__(self, model=None, answers=None):
        self.model, self.answers, self.replies = model, answers, []
        self.name = model.name if model else "replay"

    def complete(self, system, messages, schema, tick):
        if self.model:
            reply = self.model.complete(system, messages, schema, tick)
        elif self.replies:
            reply = self.replies[-1]  # a replayed model has no second attempt
        else:
            reply = self.answers
        self.replies.append(reply)
        return reply


def judge(engine: Engine, case: Case) -> dict:
    started = time.monotonic()
    proposal = engine.propose(case.text, case.clarification)
    entry = {
        "id": case.id, "question": case.text, "clarification": case.clarification,
        "seconds": round(time.monotonic() - started, 1), "attempts": len(engine.model.replies),
        "kind": proposal.kind, "message": proposal.message, "sql": proposal.sql,
        "params": proposal.params, "explanation": proposal.explanation,
        "warnings": proposal.warnings, "replies": engine.model.replies,
    }  # fmt: skip
    if proposal.kind not in case.expected:
        # A correct question that is stopped is a failure, but never a wrong answer.
        silent = proposal.kind == "ready" and not proposal.warnings
        return entry | {"outcome": "wrong" if silent else "stopped"}
    if not case.answer:
        return entry | {"outcome": "correct"}
    expected = list(engine.run(case.answer.reference).rows)
    rows = list(engine.run(proposal.sql, proposal.params).rows)
    right = matches(case.answer, expected, rows)
    outcome = "correct" if right else "warned" if proposal.warnings else "wrong"
    return entry | {"expected": expected[:30], "actual": rows[:30], "outcome": outcome}


def main() -> None:
    command, target, *rest = sys.argv[1:]
    if command == "prompt":
        engine = Engine(DEFAULT_PATH, Recorder())
        questions = "\n\n".join(
            f"{c.id}: {user_message(c.text, c.clarification, engine.catalog)}" for c in ALL
        )
        schema = json.dumps(engine._schema, ensure_ascii=False)
        Path(target).write_text(
            f"{engine._system}\n\nJSON schema of one answer:\n{schema}\n\nQuestions:\n{questions}\n",
            encoding="utf-8",
        )
        return
    log_file, answers, done = Path(target), {}, set()
    if command == "replay":
        for line in Path(rest[0]).read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                answers[item["id"]] = json.dumps(item["answer"], ensure_ascii=False)
    elif log_file.exists():
        done = {json.loads(x)["id"] for x in log_file.read_text(encoding="utf-8").splitlines()}
    wanted = set(rest[0].split(",")) if command == "ollama" and rest else {c.id for c in ALL}
    engine = Engine(DEFAULT_PATH, Recorder())
    with log_file.open("a" if done else "w", encoding="utf-8", newline="\n") as log:
        for case in ALL:
            if case.id in done or case.id not in wanted:
                continue
            local = OllamaModel("llama3.1:8b") if command == "ollama" else None
            engine.model = Recorder(local, answers.get(case.id))
            entry = judge(engine, case)
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            log.flush()
            print(case.id, entry["outcome"], entry["kind"], entry["seconds"],
                  f"x{entry['attempts']}", *entry["warnings"], entry["message"], flush=True)  # fmt: skip


if __name__ == "__main__":
    main()
