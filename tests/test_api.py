"""Real HTTP requests to a real server process thread. Only the language model is a stand-in,
and it too is reached over HTTP, through the same Ollama client as in production."""

import hashlib
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import uvicorn

from sample.build import build
from translate_to_sql.api.app import create_app
from translate_to_sql.config import ConfigError, Settings, load, save
from translate_to_sql.service import Service


def plan(table, **changes):
    empty = dict(status="ok", aggregate="none", aggregate_column="*", group_by=[], filters=[],
                 without="none", sort="none", sort_column="aggregate", limit=0)  # fmt: skip
    return {"table": table} | empty | changes


CITY = plan("customers", filters=[{"column": "customers.city", "op": "=", "values": ["رشت"]}])


class FakeOllama(ThreadingHTTPServer):
    """Speaks just enough of the Ollama API. `mode` selects how it misbehaves."""

    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.mode, self.plan, self.delay, self.calls = "ok", CITY, 0, 0
        self.pause, self.dropped = 0, False
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except ConnectionError:
            pass  # the client gave up waiting, as a timeout test wants

    def reply(self, status, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200, {"models": [{"name": "test-model"}, {"name": "other:latest"}]})

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.calls += 1
        time.sleep(self.server.delay)
        mode = self.server.mode
        if mode == "missing":
            self.reply(404, {"error": "model not found"})
        elif mode == "broken":
            self.reply(500, {"error": "secret internal detail"})
        elif mode == "garbage":
            self.reply(200, b"<html>")
        else:
            self.stream(json.dumps(self.server.plan))

    def stream(self, text):
        """Like Ollama: one JSON line per piece of the answer."""
        self.send_response(200)
        self.end_headers()
        for start in range(0, len(text), 20):
            piece = {"message": {"content": text[start : start + 20]}, "done": False}
            try:
                self.wfile.write(json.dumps(piece).encode() + b"\n")
                self.wfile.flush()
            except OSError:
                self.server.dropped = True
                return
            time.sleep(self.server.pause)
        self.wfile.write(b'{"message": {"content": ""}, "done": true}\n')


class ApiCase(unittest.TestCase):
    changes: dict = {}

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.database = build(cls.folder / "shop.db")
        cls.ollama = FakeOllama()
        cls.addClassCleanup(cls.ollama.server_close)
        cls.addClassCleanup(cls.ollama.shutdown)
        values = {
            "database": cls.database,
            "model": "test-model",
            "ollama_url": f"http://127.0.0.1:{cls.ollama.server_port}",
            "model_timeout_seconds": 2,
        }
        cls.config = cls.folder / "config.toml"
        save(cls.config, Settings(**values | cls.changes))
        cls.service = Service(cls.config)
        config = uvicorn.Config(create_app(cls.service), port=0, log_config=None)
        cls.server = uvicorn.Server(config)
        thread = threading.Thread(target=cls.server.run, daemon=True)
        thread.start()
        while not cls.server.started:
            time.sleep(0.01)
        cls.port = cls.server.servers[0].sockets[0].getsockname()[1]
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(setattr, cls.server, "should_exit", True)

    def setUp(self):
        self.ollama.mode, self.ollama.plan, self.ollama.delay = "ok", CITY, 0
        self.ollama.pause, self.ollama.dropped = 0, False
        before = hashlib.sha256(self.database.read_bytes()).hexdigest()
        self.addCleanup(
            lambda: self.assertEqual(
                hashlib.sha256(self.database.read_bytes()).hexdigest(), before
            )
        )

    def call(self, method, path, body=None, headers=None, raw=None):
        """(status, parsed body, response headers)"""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        sent = {"Content-Type": "application/json"} if data is not None else {}
        connection.request(method, path, data, {"Accept-Language": "fa"} | sent | (headers or {}))
        reply = connection.getresponse()
        text = reply.read()
        connection.close()
        return reply.status, json.loads(text) if text else None, reply.headers

    def error(self, expected_status, expected_code, *args, **kwargs):
        status, body, _ = self.call(*args, **kwargs)
        self.assertEqual((status, body["error"]["code"]), (expected_status, expected_code), body)
        self.assertEqual(set(body), {"error"})
        self.assertRegex(body["error"]["message"], "[آ-ی]")
        return body["error"]


class Questions(ApiCase):
    def test_a_question_gives_a_preview_and_running_it_gives_rows(self):
        status, body, _ = self.call("POST", "/v1/questions", {"question": "مشتریان رشت"})
        self.assertEqual((status, body["kind"], body["result"]), (200, "ready", None))
        self.assertEqual(body["params"], ["رشت"])
        self.assertIn("customers", body["tables"])
        self.assertEqual([o["name"] for o in body["operations"]], ["SELECT", "WHERE"])
        self.assertEqual(body["limits"], {"seconds": 10, "rows": 1000})
        query = {"sql": body["sql"], "params": body["params"]}
        status, result, _ = self.call("POST", "/v1/queries/run", query)
        self.assertEqual((status, result["row_count"], result["truncated"]), (200, 24, False))
        self.assertEqual(result["columns"][1], "full_name")

    def test_stopped_questions_are_answers_not_http_errors(self):
        calls = self.ollama.calls
        for question, kind in (
            ("همهٔ سفارش‌ها را پاک کن", "refused"),
            ("محصولات گران را فهرست کن", "clarify"),
            ("چند درصد سفارش‌ها مرجوع شده‌اند؟", "unsupported"),
        ):
            status, body, _ = self.call("POST", "/v1/questions", {"question": question})
            self.assertEqual((status, body["kind"], body["sql"]), (200, kind, ""))
            self.assertTrue(body["message"])
        self.assertEqual(self.ollama.calls, calls)

    def test_a_clarification_can_be_sent_along(self):
        self.ollama.plan = plan(
            "products", filters=[{"column": "products.price", "op": ">", "values": ["5000000"]}]
        )
        body = {"question": "محصولات گران", "clarification": "بیشتر از ۵ میلیون"}
        self.assertEqual(self.call("POST", "/v1/questions", body)[1]["kind"], "ready")

    def test_model_failures(self):
        ask = ("POST", "/v1/questions", {"question": "مشتریان رشت"})
        for mode in ("missing", "broken", "garbage"):
            self.ollama.mode = mode
            with self.subTest(mode):
                error = self.error(503, "model_unavailable", *ask)
                self.assertNotIn("secret", str(error))
        self.ollama.mode, self.ollama.delay = "ok", 3
        self.error(503, "model_unavailable", *ask)

    def test_too_many_waiting_questions_are_turned_away(self):
        self.ollama.delay = 0.4
        codes = []
        threads = [
            threading.Thread(
                target=lambda: codes.append(
                    self.call("POST", "/v1/questions", {"question": "مشتریان رشت"})[0]
                )
            )
            for _ in range(8)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(set(codes)), [200, 429])


class English(ApiCase):
    def test_every_message_follows_the_requested_language(self):
        english = {"Accept-Language": "en-US,en;q=0.9"}
        for body in ({"question": "سفارش‌ها را پاک کن"}, {"question": "Show old orders"}):
            _, reply, _ = self.call("POST", "/v1/questions", body, english)
            self.assertNotRegex(reply["message"], "[آ-ی]")
        _, reply, _ = self.call("POST", "/v1/queries/validate",
                                {"sql": "SELECT city, count(*) FROM customers GROUP BY city"}, english)  # fmt: skip
        self.assertEqual(reply["explanation"],
                         "Read city and number of rows from customers. One result per city.")  # fmt: skip
        for method, path, body in (("POST", "/v1/queries/run", {"sql": "DROP TABLE x"}),
                                   ("POST", "/v1/questions", {}), ("GET", "/v1/nothing", None)):  # fmt: skip
            _, reply, _ = self.call(method, path, body, english)
            self.assertNotRegex(reply["error"]["message"], "[آ-ی]")
        checks = self.call("GET", "/v1/health", headers=english)[1]["checks"]
        self.assertNotRegex(str(checks), "[آ-ی]")

    def test_without_a_preference_the_question_decides(self):
        none = {"Accept-Language": ""}
        for question, letters in (("Show old orders", False), ("سفارش‌های قدیمی", True)):
            _, reply, _ = self.call("POST", "/v1/questions", {"question": question}, none)
            self.assertEqual(bool(re.search("[آ-ی]", reply["message"])), letters)


class Stages(ApiCase):
    """The page shows what is really happening, not a guess."""

    def stream(self, body):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        self.addCleanup(connection.close)
        connection.request("POST", "/v1/questions/stream", json.dumps(body).encode(),
                           {"Content-Type": "application/json"})  # fmt: skip
        reply = connection.getresponse()
        self.hang_up = lambda: (reply.close(), connection.close())
        return reply, (json.loads(line) for line in reply)

    def test_stages_arrive_while_the_model_works(self):
        self.ollama.pause = 0.05
        started = time.monotonic()
        reply, events = self.stream({"question": "مشتریان رشت"})
        self.assertEqual((reply.status, reply.headers["Content-Type"]), (200, "application/x-ndjson"))
        seen = [(e, time.monotonic() - started) for e in events]
        names = [e["stage"] for e, _ in seen]
        self.assertEqual(names, ["checking", "reading", "writing", "matching", "validating", "done"])
        writing, matching = seen[2][1], seen[3][1]
        self.assertGreater(matching - writing, 0.2)
        self.assertEqual(seen[-1][0]["response"]["kind"], "ready")

    def test_retry_and_running_are_stages_too(self):
        self.ollama.plan = plan("customers", aggregate="count")
        _, events = self.stream({"question": "تعداد مشتریان هر شهر"})
        self.assertIn("correcting", [e["stage"] for e in events])
        self.service.change(preview=False)
        self.addCleanup(self.service.change, preview=True)
        self.ollama.plan = CITY
        events = list(self.stream({"question": "مشتریان رشت"})[1])
        self.assertEqual(events[-2]["stage"], "running")
        self.assertEqual(events[-1]["response"]["result"]["row_count"], 24)

    def test_errors_inside_the_stream_and_before_it(self):
        self.ollama.mode = "missing"
        last = list(self.stream({"question": "مشتریان رشت"})[1])[-1]
        self.assertEqual((last["stage"], last["error"]["code"]), ("error", "model_unavailable"))
        self.error(422, "invalid_request", "POST", "/v1/questions/stream", {})

    def test_leaving_stops_the_model_and_frees_the_place(self):
        self.ollama.pause = 0.1
        _, events = self.stream({"question": "مشتریان رشت"})
        while next(events)["stage"] != "writing":
            pass
        self.hang_up()
        deadline = time.monotonic() + 5
        while not self.ollama.dropped and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(self.ollama.dropped)
        self.ollama.pause = 0
        started = time.monotonic()
        status, body, _ = self.call("POST", "/v1/questions", {"question": "مشتریان رشت"})
        self.assertEqual((status, body["kind"]), (200, "ready"))
        self.assertLess(time.monotonic() - started, 2)


    def test_leaving_before_the_first_word_also_frees_the_place_at_once(self):
        self.ollama.delay = 1.9
        _, events = self.stream({"question": "مشتریان رشت"})
        while next(events)["stage"] != "reading":
            pass
        time.sleep(0.2)
        self.hang_up()
        time.sleep(0.6)
        self.ollama.delay = 0
        started = time.monotonic()
        self.assertEqual(self.call("POST", "/v1/questions", {"question": "مشتریان رشت"})[0], 200)
        self.assertLess(time.monotonic() - started, 0.7)


class Page(ApiCase):
    def fetch(self, path):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        connection.request("GET", path)
        reply = connection.getresponse()
        data = reply.read()
        connection.close()
        return reply, data

    def test_the_page_is_served_and_needs_no_other_site(self):
        reply, page = self.fetch("/")
        self.assertEqual((reply.status, reply.headers["Content-Type"]), (200, "text/html; charset=utf-8"))
        policy = reply.headers["Content-Security-Policy"]
        self.assertIn("default-src 'self'", policy)
        self.assertNotIn("unsafe", policy)
        text = page.decode()
        files = re.findall(r'(?:src|href)="([^"#]+)"', text)
        self.assertGreater(len(files), 2)
        for name in files:
            reply, data = self.fetch("/" + name)
            self.assertEqual(reply.status, 200, name)
            if name.endswith((".css", ".js")):
                text += data.decode()
        self.assertNotRegex(text.replace("http://www.w3.org/2000/svg", ""), "https?://")
        self.assertNotRegex(text, r"innerHTML|eval\(|document\.write")

    def test_nothing_outside_the_web_folder_is_served(self):
        for path in ("/../config.toml", "/%2e%2e/config.toml", "/..%5cconfig.toml", "/app.py"):
            self.assertEqual(self.fetch(path)[0].status, 404, path)


class Queries(ApiCase):
    def test_validate_explains_without_running(self):
        body = {"sql": "SELECT city, count(*) FROM customers GROUP BY city"}
        status, reply, _ = self.call("POST", "/v1/queries/validate", body)
        self.assertEqual((status, reply["kind"], reply["result"]), (200, "ready", None))
        self.assertTrue(reply["explanation"])
        for sql, kind in (("DROP TABLE orders", "refused"), ("SELEC", "unsupported")):
            status, reply, _ = self.call("POST", "/v1/queries/validate", {"sql": sql})
            self.assertEqual((status, reply["kind"]), (200, kind))

    def test_run_refuses_everything_but_one_allowed_select(self):
        for status, code, sql, params in (
            (403, "not_select", "DELETE FROM orders", []),
            (403, "not_select", "WITH x AS (SELECT 1) UPDATE products SET price = 0", []),
            (403, "multiple_statements", "SELECT 1; DROP TABLE orders", []),
            (403, "forbidden_data", "SELECT * FROM staff_accounts", []),
            (403, "forbidden_data", "SELECT sql FROM sqlite_master", []),
            (403, "forbidden_function", "SELECT load_extension('x')", []),
            (422, "parameters", "SELECT ?", []),
            (422, "parameters", "SELECT ?", [2**70]),
            (422, "syntax", "پاک کن", []),
            (422, "query_failed", "SELECT nope FROM orders", []),
        ):
            with self.subTest(sql):
                self.error(status, code, "POST", "/v1/queries/run", {"sql": sql, "params": params})

    def test_injection_in_a_parameter_is_only_text(self):
        body = {
            "sql": "SELECT * FROM customers WHERE city = ?",
            "params": ["'; DROP TABLE customers; --"],
        }
        self.assertEqual(self.call("POST", "/v1/queries/run", body)[1]["rows"], [])

    def test_slow_query_and_values_json_cannot_hold(self):
        slow = "SELECT count(*) FROM orders a, orders b, orders c"
        self.service.engine.gate.limits = type(self.service.engine.gate.limits)(seconds=0.3)
        self.error(504, "timeout", "POST", "/v1/queries/run", {"sql": slow})
        body = {"sql": "SELECT 1e999, -1e999, 9007199254740993, 5, NULL, 1.5, x'00'"}
        rows = self.call("POST", "/v1/queries/run", body)[1]["rows"]
        self.assertEqual(rows, [["inf", "-inf", "9007199254740993", 5, None, 1.5, "<1 bytes>"]])


class Requests(ApiCase):
    def test_invalid_bodies(self):
        path = "/v1/questions"
        for body in ({}, {"question": 5}, {"question": "x", "extra": 1}, [], {"question": "x" * 1001},
                     {"question": "\ud800"}):  # fmt: skip
            with self.subTest(str(body)[:30].encode("unicode_escape")):
                error = self.error(422, "invalid_request", "POST", path, body)
                self.assertNotIn("xxx", str(error))
        self.error(422, "invalid_request", "POST", path, raw=b"{broken")
        self.error(422, "invalid_request", "POST", path, raw=b"\xff\xfe")
        self.error(413, "too_large", "POST", path, raw=b'{"question":"' + b"x" * 200_000 + b'"}')
        self.error(404, "not_found", "GET", "/v1/nothing")
        self.error(404, "not_found", "GET", "/docs")
        self.error(405, "method_not_allowed", "DELETE", path)

    def test_form_and_text_bodies_from_web_pages_are_refused(self):
        body = json.dumps({"question": "مشتریان رشت"}).encode()
        for kind in ("text/plain", "application/x-www-form-urlencoded"):
            headers = {"Content-Type": kind}
            self.error(415, "json_only", "POST", "/v1/questions", raw=body, headers=headers)

    def test_other_sites_cannot_reach_the_api(self):
        port = self.port
        for host in ("evil.example", f"evil.example:{port}", "127.0.0.1.evil.example", ""):
            with self.subTest(host=host):
                self.error(403, "forbidden_host", "GET", "/v1/schema", headers={"Host": host})
        for origin in ("http://evil.example", "null", f"http://localhost:{port + 1}",
                       f"https://127.0.0.1:{port}"):  # fmt: skip
            with self.subTest(origin=origin):
                self.error(
                    403, "forbidden_origin", "GET", "/v1/schema", headers={"Origin": origin}
                )
        same = {"Origin": f"http://localhost:{port}", "Host": f"localhost:{port}"}
        status, _, headers = self.call("GET", "/v1/schema", headers=same)
        self.assertEqual(status, 200)
        self.assertNotIn("access-control-allow-origin", {k.lower() for k in headers})
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_unexpected_errors_reveal_nothing(self):
        engine = self.service.engine

        class Broken:
            def __getattr__(self, name):
                raise RuntimeError("private-detail")

        self.service._engine = Broken()
        self.addCleanup(setattr, self.service, "_engine", engine)
        with self.assertLogs("translate_to_sql", "ERROR") as logs:
            error = self.error(500, "internal", "GET", "/v1/schema")
        self.assertNotIn("private-detail", str(error) + str(logs.output))


class Information(ApiCase):
    def test_schema_lists_only_allowed_tables(self):
        body = self.call("GET", "/v1/schema")[1]
        names = {t["name"] for t in body["tables"]}
        self.assertEqual(names, {"customers", "categories", "products", "orders", "order_items"})
        orders = next(t for t in body["tables"] if t["name"] == "orders")
        self.assertEqual(orders["links"][0]["ref_table"], "customers")
        status = next(c for c in orders["columns"] if c["name"] == "status")
        self.assertIn("cancelled", status["values"])

    def test_health(self):
        body = self.call("GET", "/v1/health")[1]
        self.assertEqual((body["status"], len(body["checks"])), ("ok", 3))
        self.assertTrue(all(c["ok"] for c in body["checks"]))
        self.assertEqual(body["models"], ["test-model", "other:latest"])

    def test_openapi_documents_every_path_and_error(self):
        document = self.call("GET", "/v1/openapi.json")[1]
        self.assertEqual(document["info"]["version"], "1.0.0")
        expected = {"/v1/health", "/v1/schema", "/v1/questions", "/v1/questions/stream", "/v1/queries/validate",
                    "/v1/queries/run", "/v1/settings"}  # fmt: skip
        self.assertEqual(set(document["paths"]), expected)
        for path, methods in document["paths"].items():
            for method, operation in methods.items():
                with self.subTest(f"{method} {path}"):
                    self.assertTrue(operation["summary"] and operation["description"])
                    kinds = operation["responses"]["200"]["content"]
                    self.assertTrue(kinds.keys() & {"application/json", "application/x-ndjson"})
                    self.assertIn("403", operation["responses"])
        saved = Path(__file__).resolve().parent.parent / "guides" / "openapi.json"
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8")), document)


class ChangingSettings(ApiCase):
    def test_preview_can_be_switched_off_and_stays_so(self):
        ask = ("POST", "/v1/questions", {"question": "مشتریان رشت"})
        self.assertIsNone(self.call(*ask)[1]["result"])
        off = {"question": "مشتریان رشت", "preview": False}
        self.assertIsNone(self.call("POST", "/v1/questions", off)[1]["result"])

        status, body, _ = self.call("PATCH", "/v1/settings", {"preview": False})
        self.assertEqual((status, body["preview"]), (200, False))
        self.assertFalse(load(self.config).preview)
        self.assertEqual(self.call(*ask)[1]["result"]["row_count"], 24)
        on = {"question": "مشتریان رشت", "preview": True}
        self.assertIsNone(self.call("POST", "/v1/questions", on)[1]["result"])

        # Even now, a query with an open doubt waits for a person, and writes stay impossible.
        self.ollama.plan = plan(
            "orders", filters=[{"column": "orders.status", "op": "=", "values": ["delivered"]}]
        )
        body = self.call("POST", "/v1/questions", {"question": "سفارش‌های موفق"})[1]
        self.assertEqual((body["needs_confirmation"], body["result"]), (True, None))
        self.error(403, "not_select", "POST", "/v1/queries/run", {"sql": "DELETE FROM orders"})
        self.call("PATCH", "/v1/settings", {"preview": True})

    def test_only_installed_models_can_be_chosen(self):
        self.error(422, "unknown_model", "PATCH", "/v1/settings", {"model": "nope"})
        body = self.call("PATCH", "/v1/settings", {"model": "other:latest"})[1]
        self.assertEqual(body["model"], "other:latest")
        self.call("PATCH", "/v1/settings", {"model": "test-model"})

    def test_security_settings_are_visible_and_locked(self):
        body = self.call("GET", "/v1/settings")[1]
        allowed = [s["kind"] for s in body["statements"] if s["enabled"]]
        self.assertEqual((allowed, body["statements_locked"]), (["SELECT"], True))
        for change in ({"statements": []}, {"statements_locked": False}, {"database": "x"},
                       {"ollama_url": "http://evil.example"}):  # fmt: skip
            self.error(422, "invalid_request", "PATCH", "/v1/settings", change)


class MissingDatabase(ApiCase):
    changes = {"database": Path("does-not-exist.db")}

    def test_the_server_starts_and_explains(self):
        self.error(503, "database_unavailable", "GET", "/v1/schema")
        self.error(503, "database_unavailable", "POST", "/v1/questions", {"question": "مشتریان رشت"})
        body = self.call("GET", "/v1/health")[1]
        self.assertEqual(body["status"], "problem")
        self.assertIn("دیتابیس", next(c["message"] for c in body["checks"] if not c["ok"]))


class Starting(unittest.TestCase):
    def test_a_port_in_use_is_explained(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with socket.create_server(("127.0.0.1", 0)) as taken:
            port = taken.getsockname()[1]
            config = Path(folder.name) / "config.toml"
            config.write_text(f"port = {port}\nollama_url = 'http://127.0.0.1:9'", encoding="utf-8")
            source = Path(__file__).resolve().parent.parent / "src"
            done = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "translate_to_sql.api", str(config)],
                env=os.environ | {"PYTHONPATH": str(source)},
                capture_output=True, encoding="utf-8", timeout=20,
            )  # fmt: skip
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"پورت {port}", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


class Configuration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "config.toml"

    def test_round_trip_with_awkward_text(self):
        settings = Settings(database=self.path.resolve().parent / 'a "b"' / "داده.db", tables=("سفارش ها",), preview=False)
        save(self.path, settings)
        self.assertEqual(load(self.path), settings)

    def test_defaults_without_a_file_and_clear_errors(self):
        self.assertTrue(load(self.path).preview)
        for text in ("preview = 'no'", "unknown = 1", "port = 99999", "not toml",
                     "max_rows = 0", "ollama_url = 'file:///x'"):  # fmt: skip
            self.path.write_text(text, encoding="utf-8")
            with self.subTest(text), self.assertRaisesRegex(ConfigError, "[آ-ی]"):
                load(self.path)

    def test_the_example_file_is_the_defaults(self):
        example = Path(__file__).resolve().parent.parent / "config.example.toml"
        self.path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(load(self.path), load(self.path.with_name("none.toml")))


if __name__ == "__main__":
    unittest.main()
