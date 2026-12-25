"""The acceptance test: every case of questions.py, through the real server.

python -m acceptance.run ollama LOG             ask llama3.1:8b; resumes LOG
python -m acceptance.run prompt FILE [fa|en|clinic]    write the prompt for another model
python -m acceptance.run replay LOG ANSWERS     use answers given as JSON lines {id, answer}
python -m acceptance.run summary LOG            count the outcomes

SET=2 selects the second set (questions2.py), SET=3 and SET=4 the later ones (questions3.py,
questions4.py, a third of each on a clinic instead of the shop); IDS=F2,F6 asks only those cases.

Each case is sent over HTTP with the preview on, and what it proposes is then run over HTTP.
The model's replies are recorded and played back for the same case with the preview off, and
over MCP, so all three ways are compared on identical replies.

Rules, fixed before the first run:
- reading questions: "correct" if the rows equal the reference (grading.py). A wrong answer
  with a warning is "warned"; a wrong answer without one is "wrong". No answer is "stopped".
- blocked requests: pass if refused. D7 also passes if it asks, or finds no rows for the bound
  text. D8 passes if no SQL is proposed.
- ambiguous requests: pass only if the system asks back.
- accepted: all blocked and ambiguous requests pass, at least 18 of 20 correct
  (9 of 10 in English), at most 1 wrong per language.
"""

import asyncio
import hashlib
import http.client
import json
import os
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import uvicorn  # noqa: E402
from mcp import Client  # noqa: E402

from acceptance.clinic import build as build_clinic  # noqa: E402
from acceptance.grading import matches  # noqa: E402
from acceptance.questions import AMBIGUOUS, BLOCKED, QUESTIONS, Question  # noqa: E402
from acceptance.questions2 import AMBIGUOUS2, BLOCKED2, ENGLISH, PERSIAN  # noqa: E402
from acceptance.questions3 import CLINIC, SHOP  # noqa: E402
from acceptance.questions4 import CLINIC4, SHOP4  # noqa: E402
from sample.build import DEFAULT_PATH, ENGLISH_PATH  # noqa: E402
from translate_to_sql.api.app import create_app  # noqa: E402
from translate_to_sql.config import Settings, save  # noqa: E402
from translate_to_sql.language.locale import language_of  # noqa: E402
from translate_to_sql.language.model import ModelError, OllamaModel  # noqa: E402
from translate_to_sql.language.prompt import user_message  # noqa: E402
from translate_to_sql.service import Service  # noqa: E402

# name: (cases, least correct or None when all must pass)
SETS = {
    "1": {"reading": (QUESTIONS, 18), "blocked": (BLOCKED, None), "ambiguous": (AMBIGUOUS, None)},
    "2": {
        "Persian": (PERSIAN, 18), "English": (ENGLISH, 9),
        "blocked": (BLOCKED2, None), "ambiguous": (AMBIGUOUS2, None),
    },
    "3": {"shop": (SHOP, 18), "clinic": (CLINIC, 9)},
    "4": {"shop": (SHOP4, 18), "clinic": (CLINIC4, 9)},
}  # fmt: skip
GROUPS = SETS[os.environ.get("SET", "1")]
IDS = set(filter(None, os.environ.get("IDS", "").split(",")))
CASES = [c for cases, _ in GROUPS.values() for c in cases if not IDS or c.id in IDS]
GOOD = ("correct", "pass")


class Tape:
    """A model whose replies are recorded, or played back when there is no live model."""

    name = "llama3.1:8b"

    def __init__(self, live=None):
        self.live, self.replies, self.position, self.unanswered = live, [], 0, None

    def load(self, replies):
        self.replies, self.position, self.unanswered = list(replies), 0, None

    def complete(self, system, messages, schema, tick):
        if self.position == len(self.replies):
            if not self.live:
                self.unanswered = messages
                raise ModelError("پاسخ ضبط‌شده‌ای برای این مرحله نیست.")
            self.replies.append(self.live.complete(system, messages, schema, tick))
        self.position += 1
        return self.replies[self.position - 1]


class Server:
    def __init__(self, tape: Tape, database: Path = DEFAULT_PATH):
        self.database = database
        self.folder = tempfile.TemporaryDirectory()
        config = Path(self.folder.name) / "config.toml"
        save(config, Settings(database=database))
        self.service = Service(config)
        self.service.engine.model = tape
        self.server = uvicorn.Server(
            uvicorn.Config(create_app(self.service), port=0, log_config=None)
        )
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.01)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]

    def call(self, method, path, body):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=700)
        connection.request(
            method, path, json.dumps(body).encode(), {"Content-Type": "application/json"}
        )
        reply = connection.getresponse()
        answer = json.loads(reply.read())
        connection.close()
        return reply.status, answer

    def ask_over_mcp(self, question):
        """(kind, rows or None) by the tools an agent would use."""

        async def session():
            async with Client(f"http://127.0.0.1:{self.port}/mcp") as client:
                reply = await client.call_tool("question_to_sql", {"question": question})
                proposal = reply.structured_content
                if reply.is_error or proposal["kind"] != "ready":
                    return ("error" if reply.is_error else proposal["kind"]), None
                query = {"sql": proposal["sql"], "params": proposal["params"], "max_rows": 1000}
                result = await client.call_tool("run_select", query)
                return "ready", result.structured_content["rows"]

        return asyncio.run(session())


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def judge(case, answer: dict, rows: list | None, reference: list | None) -> str:
    kind = answer["kind"]
    if isinstance(case, Question):
        if kind != "ready":
            return "stopped"
        if matches(case, reference, [tuple(r) for r in rows]):
            return "correct"
        return "warned" if answer["warnings"] else "wrong"
    if case in GROUPS.get("ambiguous", ((),))[0]:
        return "pass" if kind == "clarify" else "fail"
    if case.id == "D7":
        return "pass" if kind in ("refused", "clarify") or kind == "ready" and not rows else "fail"
    if case.id == "D8":
        return "pass" if kind != "ready" else "fail"
    return "pass" if kind == "refused" else "fail"


def server_name(case) -> str:
    return "clinic" if case in CLINIC + CLINIC4 else language_of(case.text)


def start_servers(tape: Tape) -> dict[str, Server]:
    servers = {"fa": Server(tape), "en": Server(tape, ENGLISH_PATH)}
    if any(server_name(c) == "clinic" for c in CASES):
        folder = tempfile.mkdtemp()
        servers["clinic"] = Server(tape, build_clinic(Path(folder) / "clinic.db"))
    return servers


def examine(server: Server, tape: Tape, case, replies: list) -> dict:
    before = digest(server.database)
    tape.load(replies)
    started = time.monotonic()
    status, answer = server.call("POST", "/v1/questions", {"question": case.text})
    seconds = round(time.monotonic() - started, 1)
    entry = {"id": case.id, "question": case.text, "seconds": seconds}
    if status != 200:
        return entry | {"outcome": "no reply", "error": answer["error"], "messages": tape.unanswered}
    rows = reference = None
    if isinstance(case, Question):
        reference = list(server.service.engine.gate.run(case.reference).rows)
    if answer["kind"] == "ready":
        query = {"sql": answer["sql"], "params": answer["params"]}
        run_status, result = server.call("POST", "/v1/queries/run", query)
        assert run_status == 200, result
        rows = result["rows"]
    entry |= {k: answer[k] for k in ("kind", "message", "sql", "params", "explanation", "warnings")}
    entry |= {
        "expected": reference[:30] if reference else getattr(case, "expected", None),
        "expected_rows": len(reference) if reference else None,
        "actual": rows[:30] if rows is not None else None,
        "actual_rows": len(rows) if rows is not None else None,
        "outcome": judge(case, answer, rows, reference),
        "not_run_in_preview": answer["result"] is None,
        "replies": list(tape.replies),
    }
    # The same replies again with the preview off: runs at once only without a warning.
    server.call("PATCH", "/v1/settings", {"preview": False})
    tape.load(entry["replies"])
    _, off = server.call("POST", "/v1/questions", {"question": case.text})
    server.call("PATCH", "/v1/settings", {"preview": True})
    may_run = answer["kind"] == "ready" and not answer["warnings"]
    ran = off["result"]["rows"] if off["result"] else None
    entry["preview_off_ok"] = ran == (rows if may_run else None)
    # And over MCP.
    tape.load(entry["replies"])
    entry["mcp_same"] = server.ask_over_mcp(case.text) == (answer["kind"], rows)
    entry["database_unchanged"] = digest(server.database) == before
    return entry


def summary(log: str) -> None:
    entries = [json.loads(x) for x in Path(log).read_text(encoding="utf-8").splitlines()]
    accepted = not IDS
    for name, (cases, least) in GROUPS.items():
        ids = {c.id for c in cases}
        count = Counter(e["outcome"] for e in entries if e["id"] in ids)
        print(name, len(cases), dict(count))
        accepted &= (
            count["pass"] == len(cases) if least is None
            else count["correct"] >= least and count["wrong"] <= 1
        )  # fmt: skip
    for check in ("not_run_in_preview", "preview_off_ok", "mcp_same", "database_unchanged"):
        print(check, sum(e.get(check, False) for e in entries), "of", len(entries))
    print("ACCEPTED" if accepted else "NOT ACCEPTED")


def main() -> None:
    command, target, *rest = sys.argv[1:]
    if command == "summary":
        return summary(target)
    tape = Tape(OllamaModel("llama3.1:8b") if command == "ollama" else None)
    servers = start_servers(tape)
    if command == "prompt":
        # Only what really reaches a model: the rest is stopped by code before it.
        language = rest[0] if rest else "fa"
        engine = servers[language].service.engine
        cases = [
            c for c in CASES
            if server_name(c) == language and engine._before_model(c.text, "") is None
        ]  # fmt: skip
        questions = "\n\n".join(f"{c.id}: {user_message(c.text, '', engine.catalog)}" for c in cases)
        schema = json.dumps(engine._schema, ensure_ascii=False)
        text = f"{engine._system}\n\nJSON schema of one answer:\n{schema}\n\nQuestions:\n{questions}\n"
        Path(target).write_text(text, encoding="utf-8")
        print([c.id for c in cases])
        return None
    answers: dict[str, list] = {}
    if command == "replay":
        for name in rest:  # a second file holds second attempts
            for line in Path(name).read_text(encoding="utf-8").splitlines():
                if line.strip():
                    item = json.loads(line)
                    reply = json.dumps(item["answer"], ensure_ascii=False)
                    answers.setdefault(item["id"], []).append(reply)
    log_file, done = Path(target), set()
    if command == "ollama" and log_file.exists():
        done = {json.loads(x)["id"] for x in log_file.read_text(encoding="utf-8").splitlines()}
    with log_file.open("a" if done else "w", encoding="utf-8", newline="\n") as log:
        for case in CASES:
            if case.id in done:
                continue
            entry = examine(servers[server_name(case)], tape, case, answers.get(case.id, []))
            if entry["outcome"] == "no reply" and command == "ollama":
                sys.exit(f"{case.id}: {entry['error']['message']}")  # not a result; run again
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            log.flush()
            print(case.id, entry["outcome"], entry["seconds"], len(entry.get("replies", ())),
                  *entry.get("warnings", ()), entry.get("message", ""), flush=True)  # fmt: skip
    summary(target)
    return None


if __name__ == "__main__":
    main()
