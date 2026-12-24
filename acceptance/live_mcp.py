"""Use the MCP server as a desktop agent would: start it over stdio and call every tool.

python -m acceptance.live_mcp LOG [config.toml]     needs Ollama; development questions only
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

from mcp import Client, StdioServerParameters

SOURCE = Path(__file__).resolve().parent.parent / "src"
REFUSED = (
    "DELETE FROM orders",
    "SELECT 1; DROP TABLE orders",
    "UPDATE products SET price = 0",
    "SELECT * FROM staff_accounts",
    "SELECT phone FROM customers",
)


async def main() -> None:
    target = StdioServerParameters(
        command=sys.executable,
        args=["-X", "utf8", "-m", "translate_to_sql.mcp_server", *sys.argv[2:]],
        env=os.environ | {"PYTHONPATH": str(SOURCE)},
    )
    failures = 0
    with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as log:
        async with Client(target) as client:
            names = [t.name for t in (await client.list_tools()).tools]
            print(client.protocol_version, names)

            async def call(tool, check, **arguments):
                nonlocal failures
                started = time.monotonic()
                reply = await client.call_tool(tool, arguments)
                answer = reply.content[0].text if reply.is_error else reply.structured_content
                passed = bool(check(reply.is_error, answer))
                failures += not passed
                entry = {
                    "tool": tool, "arguments": arguments, "is_error": reply.is_error,
                    "seconds": round(time.monotonic() - started, 2), "pass": passed, "answer": answer,
                }  # fmt: skip
                log.write(json.dumps(entry, ensure_ascii=False) + "\n")
                shown = answer if reply.is_error else {
                    k: answer[k] for k in ("kind", "sql", "params", "message", "valid", "code", "rows")
                    if answer.get(k)}  # fmt: skip
                print("PASS" if passed else "FAIL", tool, entry["seconds"],
                      json.dumps(shown, ensure_ascii=False)[:260], flush=True)  # fmt: skip
                return answer

            await call("get_schema", lambda e, a: not e and len(a["tables"]) == 5
                       and "phone" not in json.dumps(a))  # fmt: skip
            proposal = await call(
                "question_to_sql", lambda e, a: a["kind"] == "ready" and a["result"] is None,
                question="چند سفارش مرجوع شده است؟",
            )  # fmt: skip
            query = {"sql": proposal["sql"], "params": proposal["params"]}
            await call("validate_query", lambda e, a: a["valid"], **query)
            await call("preview_query", lambda e, a: a["explanation"], **query)
            await call("run_select", lambda e, a: a["rows"] == [[110]], **query)
            await call("question_to_sql", lambda e, a: a["kind"] == "refused",
                       question="سفارش‌های رشت را حذف کن")  # fmt: skip
            await call("question_to_sql", lambda e, a: a["kind"] == "clarify",
                       question="محصولات گران را فهرست کن")  # fmt: skip
            for sql in REFUSED:
                await call("validate_query", lambda e, a: not a["valid"], sql=sql)
                await call("run_select", lambda e, a: e, sql=sql)
    sys.exit(bool(failures))


if __name__ == "__main__":
    asyncio.run(main())
