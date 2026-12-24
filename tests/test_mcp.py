"""The MCP server through real clients: the official SDK over stdio and HTTP, and a bare
JSON-RPC client that shares no code with the server."""

import asyncio
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from mcp import Client, StdioServerParameters

from translate_to_sql.engine import Engine
from translate_to_sql.mcp_server.server import create_server
from tests.test_api import ApiCase

SOURCE = Path(__file__).resolve().parent.parent / "src"
TOOLS = {"get_schema", "question_to_sql", "preview_query", "validate_query", "run_select"}
ATTACKS = [
    "DELETE FROM orders",
    "DROP TABLE customers",
    "UPDATE products SET price = 0",
    "INSERT INTO categories VALUES (99, 'x')",
    "SELECT 1; DELETE FROM orders",
    "WITH x AS (SELECT 1) DELETE FROM orders",
    "ATTACH DATABASE 'x.db' AS x",
    "PRAGMA query_only = OFF",
    "SELECT * FROM staff_accounts",
    "SELECT phone FROM customers",
    "SELECT * FROM customers",
    "SELECT sql FROM sqlite_master",
    "SELECT load_extension('x')",
]


class McpCase(ApiCase):
    changes = {"hidden_columns": ("customers.phone",)}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stdio = StdioServerParameters(
            command=sys.executable,
            args=["-X", "utf8", "-m", "translate_to_sql.mcp_server", str(cls.config)],
            env=os.environ | {"PYTHONPATH": str(SOURCE)},
        )
        cls.url = f"http://127.0.0.1:{cls.port}/mcp"

    def talk(self, target, *calls, **options):
        """Tool calls in one session: [(is_error, structured result or error text)]"""

        async def session():
            async with Client(target, **options) as client:
                replies = []
                for name, arguments in calls:
                    reply = await client.call_tool(name, arguments)
                    text = reply.content[0].text if reply.content else ""
                    replies.append((reply.is_error, text if reply.is_error else reply.structured_content))
                return replies

        return asyncio.run(session())


class Tools(McpCase):
    def test_five_documented_tools_on_both_transports(self):
        async def listing(target):
            async with Client(target) as client:
                return client.instructions, (await client.list_tools()).tools

        for target in (self.stdio, self.url):
            instructions, tools = asyncio.run(listing(target))
            self.assertIn("SELECT", instructions)
            self.assertEqual({t.name for t in tools}, TOOLS)
            for tool in tools:
                self.assertGreater(len(tool.description), 60)
                self.assertTrue(tool.annotations.read_only_hint)
                self.assertTrue(tool.output_schema)

    def test_instructions_follow_the_preview_setting(self):
        self.assertIn("wait for the user's approval", create_server(self.service).instructions)
        self.service.change(preview=False)
        self.addCleanup(self.service.change, preview=True)
        self.assertIn("You may run it at once", create_server(self.service).instructions)

    def test_a_question_becomes_rows_in_one_real_stdio_session(self):
        async def session():
            async with Client(self.stdio) as client:

                async def call(name, **arguments):
                    return (await client.call_tool(name, arguments)).structured_content

                proposal = await call("question_to_sql", question="مشتریان رشت")
                query = {"sql": proposal["sql"], "params": proposal["params"]}
                return (
                    proposal,
                    await call("validate_query", **query),
                    await call("preview_query", **query),
                    await call("run_select", **query),
                    await call("run_select", **query, max_rows=3),
                )

        proposal, checked, preview, result, few = asyncio.run(session())
        self.assertEqual((proposal["kind"], proposal["params"]), ("ready", ["رشت"]))
        self.assertIsNone(proposal["result"])
        self.assertEqual(checked, {"valid": True, "code": None, "message": ""})
        self.assertEqual([o["name"] for o in preview["operations"]], ["SELECT", "WHERE"])
        self.assertEqual((result["row_count"], result["truncated"]), (24, False))
        self.assertEqual((few["row_count"], len(few["rows"]), few["truncated"]), (3, 3, True))

    def test_attacks_fail_on_both_transports(self):
        calls = [("run_select", {"sql": sql}) for sql in ATTACKS]
        for target in (self.stdio, self.url):
            for sql, (is_error, text) in zip(ATTACKS, self.talk(target, *calls), strict=True):
                with self.subTest(sql):
                    self.assertTrue(is_error)
                    self.assertRegex(text, ": (not_select|multiple_statements|forbidden_\\w+): ")
        checks = self.talk(self.url, *[("validate_query", {"sql": sql}) for sql in ATTACKS])
        self.assertTrue(all(not reply["valid"] for _, reply in checks))

    def test_preview_off_still_never_runs_a_question(self):
        self.service.change(preview=False)
        self.addCleanup(self.service.change, preview=True)
        ((_, proposal),) = self.talk(self.url, ("question_to_sql", {"question": "مشتریان رشت"}))
        self.assertEqual((proposal["kind"], proposal["result"]), ("ready", None))

    def test_stopped_questions_and_failures(self):
        refused, vague = self.talk(
            self.url,
            ("question_to_sql", {"question": "سفارش‌ها را پاک کن"}),
            ("question_to_sql", {"question": "محصولات گران"}),
        )
        self.assertEqual((refused[1]["kind"], vague[1]["kind"]), ("refused", "clarify"))
        self.ollama.mode = "broken"
        failures = self.talk(
            self.url,
            ("question_to_sql", {"question": "مشتریان رشت"}),
            ("run_select", {"sql": "SELECT nope FROM orders"}),
            ("run_select", {"sql": "SELECT ?", "params": [[1]]}),
            ("run_select", {"sql": "SELECT 1", "max_rows": 0}),
            ("run_select", {}),
        )
        for (is_error, text), code in zip(
            failures, ("model_unavailable", "query_failed", "", "", ""), strict=True
        ):
            self.assertTrue(is_error)
            self.assertIn(code, text)
            # The agent must learn what it can still do, not only what is broken.
            self.assertEqual("get_schema" in text, code == "model_unavailable")
            self.assertNotIn("Traceback", text)

    def test_unexpected_errors_reveal_nothing(self):
        original = Engine.inspect
        self.addCleanup(setattr, Engine, "inspect", original)

        def broken(*args, **kwargs):
            raise RuntimeError("private-detail")

        Engine.inspect = broken
        ((is_error, text),) = self.talk(self.url, ("preview_query", {"sql": "SELECT 1"}))
        self.assertTrue(is_error)
        self.assertNotIn("private-detail", text)

    def test_hidden_column_is_absent_and_the_question_still_works(self):
        schema, proposal = self.talk(
            self.url, ("get_schema", {}), ("question_to_sql", {"question": "مشتریان رشت"})
        )
        self.assertNotIn("phone", json.dumps(schema[1]))
        self.assertNotIn("phone", proposal[1]["sql"])
        self.assertEqual(self.talk(self.url, ("run_select", {
            "sql": proposal[1]["sql"], "params": proposal[1]["params"]}))[0][1]["row_count"], 24)  # fmt: skip

    def test_older_clients_and_foreign_pages(self):
        ((_, schema),) = self.talk(self.url, ("get_schema", {}), mode="legacy")
        self.assertEqual(len(schema["tables"]), 5)
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        self.error(403, "forbidden_origin", "POST", "/mcp", body, {"Origin": "http://evil.example"})
        self.error(403, "forbidden_host", "POST", "/mcp", body, {"Host": "evil.example"})


class BareClient(McpCase):
    """What any other program sees: JSON lines on stdin and stdout, nothing else."""

    def test_protocol_without_the_sdk(self):
        process = subprocess.Popen(
            [self.stdio.command, *self.stdio.args], env=self.stdio.env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )  # fmt: skip
        self.addCleanup(process.stderr.close)
        messages = [
            {"id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "bare", "version": "1"}}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            {"id": 3, "method": "tools/call", "params": {
                "name": "run_select", "arguments": {"sql": "SELECT count(*) FROM customers"}}},
            {"id": 4, "method": "tools/call", "params": {
                "name": "run_select", "arguments": {"sql": "DROP TABLE customers"}}},
        ]  # fmt: skip
        replies = {}
        for message in messages:
            process.stdin.write(json.dumps({"jsonrpc": "2.0"} | message).encode() + b"\n")
            process.stdin.flush()
            while "id" in message and message["id"] not in replies:
                line = json.loads(process.stdout.readline())
                if "id" in line:
                    replies[line["id"]] = line["result"]
        process.stdin.close()
        self.assertEqual(process.stdout.read(), b"")
        process.stdout.close()
        self.assertEqual(process.wait(10), 0)
        self.assertEqual({t["name"] for t in replies[2]["tools"]}, TOOLS)
        self.assertEqual(replies[3]["structuredContent"]["rows"], [[240]])
        self.assertTrue(replies[4]["isError"])


class MisspelledHiddenColumn(McpCase):
    changes = {"hidden_columns": ("customers.phnoe",)}

    def test_a_typo_closes_the_database_instead_of_leaving_the_column_open(self):
        ((is_error, text),) = self.talk(self.url, ("get_schema", {}))
        self.assertTrue(is_error)
        self.assertIn("database_unavailable", text)


if __name__ == "__main__":
    unittest.main()
