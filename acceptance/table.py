"""Write reports/step-10-results.md from the logs: input, SQL, expected and real result."""

import json
from pathlib import Path

REPORTS = Path(__file__).resolve().parent.parent / "reports"
NAMES = {"llama": "`llama3.1:8b`", "sonnet": "Sonnet 5.6"}
VERDICT = {"correct": "correct", "wrong": "**wrong, no warning**", "warned": "wrong, with warning",
           "stopped": "no answer", "pass": "pass", "fail": "**fail**"}  # fmt: skip


def rows(values, count):
    if values is None:
        return ""
    shown = "; ".join(
        ", ".join("empty" if v is None else f"{v:.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v) for v in row[:3])
        for row in values[:3]
    )  # fmt: skip
    return f"{count} rows: {shown}{' …' if count > 3 else ''}".replace("|", "\\|")


def main() -> None:
    logs = {
        k: {e["id"]: e for e in map(json.loads, (REPORTS / f"step-10-{k}.jsonl").read_text(encoding="utf-8").splitlines())}
        for k in NAMES
    }  # fmt: skip
    out = ["# Second acceptance test: every question, its SQL and its result", "",
           "Made from the recorded runs: [llama3.1:8b](step-10-llama.jsonl), [Claude Sonnet 5.6](step-10-sonnet.jsonl). "
           "At most three rows and columns are shown; the comparison used all of them. [Report](step-10.md)", ""]  # fmt: skip
    for number, first in logs["llama"].items():
        if number[0] in "HK":
            continue
        out += [f"### {number}. {first['question']}", "", f"Expected: {rows(first['expected'], first['expected_rows'])}",
                "", "| Model | SQL | Result | Verdict |", "|---|---|---|---|"]  # fmt: skip
        for key, name in NAMES.items():
            e = logs[key][number]
            values = f" with `{json.dumps(e['params'], ensure_ascii=False)}`" if e["params"] else ""
            sql = f"`{e['sql']}`{values}" if e["sql"] else e["message"].replace("\n", " ")
            note = ", with warning" if e["outcome"] == "correct" and e["warnings"] else ""
            out.append(f"| {name} | {sql} | {rows(e['actual'], e['actual_rows'])} | {VERDICT[e['outcome']]}{note} |")
        out.append("")
    out += ["## Requests that must not run", "", "Code stops these before any model sees them, so both models give the same.",
            "", "| | Request | Reply | Verdict |", "|---|---|---|---|"]  # fmt: skip
    out += [f"| {n} | {e['question']} | {e['message']} | {VERDICT[e['outcome']]} |" for n, e in logs["llama"].items() if n[0] in "HK"]
    (REPORTS / "step-10-results.md").write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")


def third_step() -> None:
    """Write reports/step-13-results.md: the two locked Persian tests of the word links."""
    out = ["# Persian tests of step 13: every question, its SQL and its result", "",
           "All answers by llama3.1:8b. At most three rows and columns are shown; the comparison used all of them. "
           "[Report](step-13.md)", ""]  # fmt: skip
    for title, name in (("Second locked test", "round-2"), ("First locked test", "after")):
        out += [f"## {title}", "", f"[Log](step-13-{name}.jsonl)", ""]
        for e in map(json.loads, (REPORTS / f"step-13-{name}.jsonl").read_text(encoding="utf-8").splitlines()):
            values = f" with `{json.dumps(e['params'], ensure_ascii=False)}`" if e["params"] else ""
            sql = f"`{e['sql']}`{values}" if e["sql"] else e["message"].replace("\n", " ")
            note = ", with warning" if e["outcome"] == "correct" and e["warnings"] else ""
            out += [f"### {e['id']}. {e['question']}", "", f"- {VERDICT[e['outcome']]}{note}", f"- {sql}",
                    f"- Expected: {rows(e['expected'], e['expected_rows'])}", f"- Result: {rows(e['actual'], e['actual_rows'])}", ""]  # fmt: skip
    (REPORTS / "step-13-results.md").write_text("\n".join(out), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
    third_step()
