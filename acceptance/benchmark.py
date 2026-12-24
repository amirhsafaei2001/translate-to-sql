"""Step 3: compare two ways of getting SQL from a model, on the tuning questions only.

python -m acceptance.benchmark prompt METHOD FILE     write the full prompt for another model
python -m acceptance.benchmark ollama METHOD LOG      ask the local model and grade; resumes LOG
python -m acceptance.benchmark grade  METHOD LOG FILE grade answers given as JSON lines
METHOD is "direct" (the model writes SQL) or "plan" (the model fills in a query plan).
"""

import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from acceptance.grading import matches  # noqa: E402
from acceptance.tuning import TUNING  # noqa: E402
from sample.build import DEFAULT_PATH  # noqa: E402
from translate_to_sql.database.catalog import read_catalog  # noqa: E402
from translate_to_sql.database.schema import read_schema  # noqa: E402
from translate_to_sql.language.plan import PlanError, build_sql, plan_schema  # noqa: E402
from translate_to_sql.language.text import mentioned_values  # noqa: E402
from translate_to_sql.security import AccessPolicy, QueryFailed, QueryRejected, SQLiteGate  # noqa: E402

MODEL = "llama3.1:8b"
DIRECT_SCHEMA = {
    "type": "object",
    "properties": {"sql": {"type": "string"}},
    "required": ["sql"],
}
DIRECT = """\
You turn a user's question into one SQLite SELECT query for the database below.
Rules:
- Use only the listed tables and columns; a column exists only in its own table.
- JOIN only along the listed links, and only tables the question needs.
- Use every value listed as mentioned in the question. Add no other conditions.
- "هر", "each", "per", "به تفکیک" or comparing groups: GROUP BY, showing the group and the number.
- ORDER BY and LIMIT only when the question asks for a ranking or a number of rows.
Answer with JSON: {"sql": "..."}

Examples from another database, books(title, pages, author_id), authors(id, name, country):
"کتاب‌های بیشتر از ۳۰۰ صفحه" -> {"sql":"SELECT title FROM books WHERE pages > 300"}
"دو کشوری که بیشترین نویسنده را دارند" -> {"sql":"SELECT country, count(*) FROM authors \
GROUP BY country ORDER BY count(*) DESC LIMIT 2"}
"دو کتابی که از همه طولانی‌ترند" -> {"sql":"SELECT title, pages FROM books ORDER BY pages DESC LIMIT 2"}
"مجموع صفحات کتاب‌های هر کشور" -> {"sql":"SELECT authors.country, sum(books.pages) FROM books \
JOIN authors ON books.author_id = authors.id GROUP BY authors.country"}

"""
PLAN = """\
You turn a user's question into a query plan for the database below. Code writes the SQL and
the joins; you only choose. Answer with JSON containing every field:
- table: what is listed or counted.
- aggregate: none to list rows; count, sum, avg, min or max to calculate.
- aggregate_column: the column to calculate; "*" for none and count.
- group_by: columns for "each", "per" (هر، به تفکیک) or for comparing groups; else [].
  Always [] when aggregate is none. Columns of linked tables are allowed.
  Dates can be grouped with "table.column by month" or "table.column by year".
- filters: use every value listed as mentioned in the question. Add no other conditions.
  Several values with "=" mean any of them. Years: op in_year.
- without: a table whose rows must be missing ("customers without orders"); else "none".
- sort: highest or lowest for ranking; else none.
- sort_column: "aggregate" when calculating, else the column to rank by.
- limit: how many rows the question asks for; 0 for all.

Examples from another database, books(title, pages, author_id), authors(id, name, country):
"کتاب‌های بیشتر از ۳۰۰ صفحه" -> {"table":"books","aggregate":"none","aggregate_column":"*",\
"group_by":[],"filters":[{"column":"books.pages","op":">","values":["300"]}],"without":"none",\
"sort":"none","sort_column":"aggregate","limit":0}
"دو کشوری که بیشترین نویسنده را دارند" -> {"table":"authors","aggregate":"count",\
"aggregate_column":"*","group_by":["authors.country"],"filters":[],"without":"none",\
"sort":"highest","sort_column":"aggregate","limit":2}
"دو کتابی که از همه طولانی‌ترند" -> {"table":"books","aggregate":"none","aggregate_column":"*",\
"group_by":[],"filters":[],"without":"none","sort":"highest","sort_column":"books.pages","limit":2}
"مجموع صفحات کتاب‌های هر کشور" -> {"table":"books","aggregate":"sum",\
"aggregate_column":"books.pages","group_by":["authors.country"],"filters":[],"without":"none",\
"sort":"none","sort_column":"aggregate","limit":0}

"""


class Bench:
    def __init__(self, method: str):
        schema = read_schema(DEFAULT_PATH)
        self.gate = SQLiteGate(DEFAULT_PATH, AccessPolicy.from_schema(schema))
        self.catalog = read_catalog(schema, self.gate)
        self.method = method
        self.prompt = (PLAN if method == "plan" else DIRECT) + self.catalog.describe()
        self.format = plan_schema(self.catalog) if method == "plan" else DIRECT_SCHEMA

    def grade(self, question, answer: str, seconds: float | None) -> dict:
        """correct, wrong (it ran and nothing warned) or error (stopped before an answer)."""
        entry = {"id": question.id, "question": question.text, "seconds": seconds}
        expected = list(self.gate.run(question.reference).rows)
        entry |= {"answer": answer, "expected": expected[:30]}
        try:
            data = json.loads(answer)
            if self.method == "plan":
                sql, params = build_sql(data, self.catalog)
            else:
                sql, params = data["sql"], []
            entry |= {"sql": sql, "params": params}
            rows = list(self.gate.run(sql, params).rows)
        except (ValueError, KeyError, TypeError, PlanError, QueryRejected, QueryFailed) as error:
            return entry | {"outcome": "error", "reason": f"{type(error).__name__}: {error}"}
        outcome = "correct" if matches(question, expected, rows) else "wrong"
        return entry | {"row_count": len(rows), "actual": rows[:30], "outcome": outcome}

    def message(self, text: str) -> str:
        """The question, plus the known values code found in it."""
        found = mentioned_values(text, self.catalog)
        if not found:
            return text
        return text + "\nMentioned: " + "; ".join(f"{t}.{c} = {v}" for t, c, v in found)

    def ask(self, text: str) -> str:
        body = {
            "model": MODEL,
            "stream": False,
            "format": self.format,
            "keep_alive": "10m",
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 300},
            "messages": [
                {"role": "system", "content": self.prompt},
                {"role": "user", "content": self.message(text)},
            ],
        }
        request = urllib.request.Request(
            "http://127.0.0.1:11434/api/chat",
            json.dumps(body).encode(),
            {"Content-Type": "application/json"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=300) as reply:
            return json.load(reply)["message"]["content"]


def main() -> None:
    command, method, target, *rest = sys.argv[1:]
    bench = Bench(method)
    if command == "prompt":
        questions = "\n".join(f"{q.id}: {bench.message(q.text)}" for q in TUNING)
        schema = json.dumps(bench.format, ensure_ascii=False)
        Path(target).write_text(
            f"{bench.prompt}\n\nJSON schema of one answer:\n{schema}\n\nQuestions:\n{questions}\n",
            encoding="utf-8",
        )
        return
    answers = {}
    if command == "grade":
        for line in Path(rest[0]).read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                answers[item["id"]] = json.dumps(item["answer"], ensure_ascii=False)
    log_file, done = Path(target), set()
    if command == "ollama" and log_file.exists():  # continue an interrupted run
        done = {json.loads(x)["id"] for x in log_file.read_text(encoding="utf-8").splitlines()}
    with log_file.open("a" if done else "w", encoding="utf-8", newline="\n") as log:
        for question in TUNING:
            if question.id in done:
                continue
            started = time.monotonic()
            answer = answers[question.id] if answers else bench.ask(question.text)
            seconds = None if answers else round(time.monotonic() - started, 1)
            entry = bench.grade(question, answer, seconds)
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            log.flush()
            print(question.id, entry["outcome"], seconds, entry.get("reason", ""), flush=True)


if __name__ == "__main__":
    main()
