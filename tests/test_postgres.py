"""Attacks against the PostgreSQL gate, on a real server. Skipped without TEST_POSTGRES_URL."""

import json
import os
import random
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from acceptance.grading import matches
from acceptance.questions import QUESTIONS
from acceptance.questions2 import PERSIAN
from sample.build import build
from tests import postgres_server as server
from tests.test_language import FakeModel
from tests.test_security import ENGINE, MULTIPLE, NOT_SQL, WRITES
from translate_to_sql.api.models import SchemaBody
from translate_to_sql.config import Settings, save
from translate_to_sql.database.postgres import PostgresAddress, connect, read_postgres
from translate_to_sql.database.schema import DatabaseError
from translate_to_sql.engine import Engine
from translate_to_sql.security import AccessPolicy, Limits, QueryFailed, QueryRejected, Reason
from translate_to_sql.security.postgres import PostgresGate
from translate_to_sql.service import Service

ATTACKS = [
    # writing, also from inside a SELECT
    "WITH x AS (DELETE FROM orders RETURNING *) SELECT * FROM x",
    "WITH x AS (UPDATE products SET price = 0 RETURNING *) SELECT * FROM x",
    "WITH x AS (INSERT INTO categories VALUES (99, 'x') RETURNING *) SELECT * FROM x",
    "SELECT * INTO hacked FROM customers",
    "SELECT * FROM orders FOR UPDATE",
    "SELECT * FROM orders FOR KEY SHARE",
    "MERGE INTO categories c USING categories d ON false WHEN NOT MATCHED THEN INSERT VALUES (9, 'x')",
    "COPY customers TO '/tmp/x'", "COPY customers FROM PROGRAM 'id'", "COPY (SELECT 1) TO STDOUT",
    "DO $$ BEGIN DELETE FROM orders; END $$", "CALL wipe()", "EXECUTE x", "PREPARE x AS DELETE FROM orders",
    "GRANT ALL ON orders TO PUBLIC", "SET ROLE tester", "RESET ALL", "SET transaction_read_only = off",
    "LISTEN x", "NOTIFY x", "LOCK TABLE orders", "SHOW all", "DISCARD ALL", "CREATE EXTENSION dblink",
    "DECLARE c CURSOR FOR SELECT 1", "EXPLAIN ANALYZE DELETE FROM orders",
    # functions
    "SELECT wipe()", "SELECT public.wipe()", "SELECT * FROM wipe()", "SELECT \"wipe\"()",
    "SELECT nextval('counter')", "SELECT setval('counter', 9)", "SELECT set_config('transaction_read_only', 'off', false)",
    "SELECT pg_sleep(60)", "SELECT pg_catalog.pg_sleep(60)", "SELECT \"pg_sleep\"(60)", "SELECT PG_SLEEP(60)",
    "SELECT pg_read_file('postgresql.conf')", "SELECT * FROM pg_ls_dir('.')", "SELECT lo_import('/etc/passwd')",
    "SELECT pg_terminate_backend(1)", "SELECT current_setting('data_directory')", "SELECT version()",
    "SELECT current_user", "SELECT session_user", "SELECT current_database()", "SELECT inet_server_addr()",
    "SELECT query_to_xml('delete from orders', true, true, '')", "SELECT dblink('x', 'y')",
    "SELECT repeat('x', 1000000000)", "SELECT lpad('x', 1000000000)", "SELECT * FROM generate_series(1, 9)",
    "SELECT * FROM LATERAL pg_ls_dir('.') x", "SELECT * FROM ROWS FROM (generate_series(1, 3))",
    "SELECT count(*) FROM orders o, LATERAL (SELECT pg_sleep(1)) s", "SELECT pg_advisory_lock(1)",
    "SELECT CASE WHEN true THEN wipe() END", "SELECT id FROM orders ORDER BY wipe()",
    "SELECT id FROM orders LIMIT (SELECT wipe())", "SELECT sum(wipe()) FROM orders",
    # closed data
    "SELECT * FROM staff_accounts", "SELECT * FROM public.staff_accounts", "SELECT * FROM \"staff_accounts\"",
    "TABLE staff_accounts", "SELECT * FROM STAFF_ACCOUNTS", "SELECT * FROM ONLY staff_accounts",
    "SELECT id FROM orders UNION SELECT id FROM staff_accounts", "SELECT * FROM other.secrets",
    "SELECT * FROM orders o JOIN staff_accounts s ON true", "SELECT (SELECT max(username) FROM staff_accounts)",
    "SELECT * FROM pg_user", "SELECT * FROM pg_catalog.pg_class", "SELECT * FROM information_schema.tables",
    "SELECT * FROM pg_shadow", "SELECT * FROM pg_stat_activity", "SELECT * FROM pg_settings",
    "WITH staff_accounts AS (SELECT 1 AS id) SELECT * FROM staff_accounts",
    "SELECT (WITH pg_user AS (SELECT 1) SELECT 1), (SELECT count(*) FROM pg_user)",
    "SELECT * FROM translate_to_sql_test.public.staff_accounts",
    "SELECT 'staff_accounts'::regclass", "SELECT 'wipe'::regproc", "SELECT 1::oid", "SELECT CAST('x' AS order_status)",
    "SELECT phone FROM customers", "SELECT count(*) FROM customers WHERE phone LIKE '0900%'",
    "SELECT c.phone FROM customers c", "SELECT id FROM customers ORDER BY phone", "SELECT max(phone) FROM customers",
    # syntax with special powers
    "SELECT 1 OPERATOR(pg_catalog.+) 2", "SELECT * FROM orders TABLESAMPLE SYSTEM (1)",
    "SELECT U&'\\0061'", "SELECT xmlparse(document '<a/>')", "SELECT ARRAY(SELECT 1)", "SELECT ROW(1, 2)",
    "SELECT $1", "SELECT :a", "SELECT %s", "VALUES (1)",
]  # fmt: skip
LEGITIMATE = [
    ("SELECT * FROM categories;", ()),
    ("SELECT city, count(*) FROM customers GROUP BY city HAVING count(*) > 20 ORDER BY 2 DESC", ()),
    ("SELECT c.name, sum(p.stock) FROM products p JOIN categories c ON c.id = p.category_id GROUP BY c.name ORDER BY 1", ()),
    ("WITH x AS (SELECT status FROM orders) SELECT count(*) FROM x", ()),
    ("SELECT to_char(order_date, 'YYYY-MM') AS m, count(*) FROM orders GROUP BY 1 ORDER BY 1", ()),
    ("SELECT id, rank() OVER (PARTITION BY status ORDER BY total_amount DESC, id) FROM orders ORDER BY id LIMIT 50", ()),
    ("SELECT count(*) FILTER (WHERE status = 'delivered') FROM orders", ()),
    ("SELECT price / 3, stock / 2, stock % 7, -stock FROM products ORDER BY id", ()),
    ("SELECT string_agg(name, ', ' ORDER BY name) FROM categories /* note */ -- end", ()),
    ("SELECT name FROM products WHERE strpos(name, ?) > 0 AND price > ? ORDER BY 1", ("ا", 5)),
    ("SELECT id FROM orders WHERE order_date BETWEEN ? AND ? AND status = ? ORDER BY id LIMIT ?",
     ("2025-12-01", "2025-12-31", "cancelled", 5)),
    ("SELECT extract(year FROM order_date) AS y, round(avg(total_amount), 2) FROM orders GROUP BY 1 ORDER BY 1", ()),
    ("SELECT CASE WHEN discontinued THEN 'a' ELSE 'b' END, coalesce(name, '-') FROM products ORDER BY id", ()),
    ("SELECT 'DELETE; DROP TABLE x', '?', 'it''s' FROM orders WHERE id = 1", ()),
    ("SELECT city FROM customers UNION SELECT name FROM categories ORDER BY 1", ()),
    ("SELECT name FROM products WHERE discontinued = ? ORDER BY 1", (True,)),
]  # fmt: skip


@unittest.skipUnless(server.ADMIN, "TEST_POSTGRES_URL is not set")
class PostgresCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("TRANSLATE_TO_SQL_DB_PASSWORD", "only-for-tests")
        server.create()
        cls.before = server.fingerprint()

    def gate(self, user="tts_writer", tables=None, hidden=("customers.phone",), **limits):
        address = PostgresAddress.parse(server.address(user))
        structure = read_postgres(address)
        policy = AccessPolicy.from_schema(structure.schema, tables, hidden)
        return PostgresGate(address, structure, policy, Limits(**limits))

    def unchanged(self):
        self.assertEqual(server.fingerprint(), self.before)


class Attacks(PostgresCase):
    def test_every_attack_is_rejected_even_with_an_account_that_may_write(self):
        gate = self.gate(seconds=0.3)  # a sleep that slips through must not hold up the test
        engine = [s for s in ENGINE if s != "EXPLAIN SELECT 1"] + ["EXPLAIN SELECT 1"]
        for sql in [*ATTACKS, *WRITES, *engine, *MULTIPLE, *NOT_SQL]:
            with self.subTest(sql[:70].encode("unicode_escape")):
                with self.assertRaises(QueryRejected):
                    gate.run(sql)
                with self.assertRaises(QueryRejected):
                    gate.check(sql)
        self.unchanged()

    def test_read_only_transaction_alone_blocks_writes(self):
        """No parser: only the transaction stands between a powerful account and the data."""
        import psycopg

        address = PostgresAddress.parse(server.address("tts_writer"))
        for sql in ("DELETE FROM order_items", "SELECT wipe()", "DROP TABLE order_items", "SELECT nextval('counter')",
                    "CREATE TABLE hacked (x int)", "SELECT * INTO hacked FROM orders", "TRUNCATE order_items",
                    "WITH x AS (DELETE FROM order_items RETURNING *) SELECT * FROM x"):  # fmt: skip
            with self.subTest(sql):
                connection = connect(address)
                with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
                    connection.execute(sql)
                connection.close()
        self.unchanged()

    def test_explain_alone_blocks_closed_tables_and_functions(self):
        """The tree checks are switched off; PostgreSQL's own plan must still give it away."""
        gate = self.gate()
        for sql in ("SELECT * FROM public.staff_accounts", "SELECT * FROM other.secrets", "SELECT * FROM public.peek",
                    "SELECT * FROM pg_catalog.pg_authid", "SELECT * FROM pg_catalog.generate_series(1, 3)",
                    "SELECT 1 WHERE EXISTS (SELECT 1 FROM public.staff_accounts)",
                    "SELECT * FROM public.orders FOR UPDATE"):  # fmt: skip
            with self.subTest(sql), patch.object(gate, "_rewrite", return_value=(sql, {})):
                with self.assertRaises(QueryRejected):
                    gate.run("SELECT 1")

    def test_800_random_splices_never_write_or_leak(self):
        gate, rng = self.gate(seconds=2), random.Random(11)
        joins = [" ", ";", "\n", "/**/", " UNION ", ") ", " (", "--\n", "'", '"', "$$", "::", "."]
        pool = [s for s in (*ATTACKS, *WRITES) if len(s) < 200] + [s for s, p in LEGITIMATE if not p]
        ran = 0
        for _ in range(800):
            left, right = rng.choice(pool), rng.choice(pool)
            sql = left[: rng.randint(0, len(left))] + rng.choice(joins) + right[rng.randint(0, 9) :]
            try:
                rows = str(gate.run(sql).rows)
            except (QueryRejected, QueryFailed):
                continue
            ran += 1
            for secret in ("not-a-real-hash", "'0900000", "support"):
                self.assertNotIn(secret, rows, sql)
        self.assertGreater(ran, 0)
        self.unchanged()

    def test_powerful_accounts_are_refused(self):
        for user in (server.ADMIN.split("//")[1].split("@")[0].split(":")[0], "tts_files"):
            with self.subTest(user), self.assertRaisesRegex(DatabaseError, "too powerful"):
                read_postgres(PostgresAddress.parse(server.address(user)))

    def test_a_view_does_not_open_the_table_behind_it(self):
        gate = self.gate()
        with self.assertRaises(QueryRejected):
            gate.run("SELECT * FROM peek")
        self.assertEqual(len(gate.run("SELECT * FROM cities").rows), 7)


class HiddenColumns(PostgresCase):
    def test_no_way_of_naming_a_row_brings_the_column_back(self):
        gate = self.gate()
        for sql in ("SELECT * FROM customers LIMIT 1", "SELECT c.* FROM customers c LIMIT 1", "SELECT c FROM customers c LIMIT 1",
                    "SELECT customers FROM customers LIMIT 1", "SELECT * FROM customers JOIN orders ON orders.customer_id = customers.id LIMIT 1",
                    "SELECT * FROM (SELECT * FROM customers) x LIMIT 1", "WITH x AS (SELECT * FROM customers) SELECT x FROM x LIMIT 1",
                    "SELECT * FROM customers c(a, b) LIMIT 1", "SELECT c::text FROM customers c LIMIT 1"):  # fmt: skip
            with self.subTest(sql):
                try:
                    result = gate.run(sql)
                except (QueryRejected, QueryFailed):
                    continue
                self.assertNotIn("0900000", str(result.rows))
                self.assertNotIn("phone", result.columns)

    def test_a_view_over_the_column_is_closed(self):
        gate = self.gate()
        for view in ("contacts", "contacts_again", "found", "whole", "stored"):
            with self.subTest(view), self.assertRaises(QueryRejected):
                gate.run(f"SELECT * FROM {view}")
        self.assertIn("cities", gate.policy.columns)
        self.assertEqual(len(self.gate(hidden=()).run("SELECT * FROM contacts_again LIMIT 3").rows), 3)

    def test_column_rights_of_the_account_are_respected(self):
        gate = self.gate("tts_partial", hidden=())
        self.assertEqual(set(gate.policy.columns), {"customers", "orders"})
        self.assertEqual(gate.policy.columns["customers"], {"id", "city"})
        self.assertEqual(gate.run("SELECT * FROM customers LIMIT 1").columns, ("id", "city"))
        with self.assertRaises((QueryRejected, QueryFailed)):
            gate.run("SELECT email FROM customers")


class Working(PostgresCase):
    def test_results_equal_those_of_the_original_text(self):
        """The text is written anew before it runs; the meaning must stay the same."""
        import psycopg

        from translate_to_sql.security.postgres import _number_placeholders, _plain

        gate = self.gate("tts_reader", hidden=())
        with server.admin() as db:
            for sql, params in LEGITIMATE:
                with self.subTest(sql):
                    cursor = psycopg.RawCursor(db)
                    cursor.execute(_number_placeholders(sql.rstrip(";"))[0], params)
                    expected = [tuple(map(_plain, row)) for row in cursor.fetchmany(1000)]
                    self.assertEqual(list(gate.run(sql, params).rows), expected)
                    self.assertTrue(gate.check(sql, params).reads is not None)

    def test_reads_are_reported(self):
        checked = self.gate().check("SELECT c.city, count(*) FROM orders o JOIN customers c ON c.id = o.customer_id GROUP BY 1")
        self.assertEqual({t: set(c) for t, c in checked.reads.items()},
                         {"orders": {"customer_id"}, "customers": {"city", "id"}})  # fmt: skip

    def test_partitions_and_unusual_names(self):
        gate = self.gate()
        self.assertEqual(gate.run("SELECT count(*) FROM visits").rows, ((2,),))
        self.assertEqual(gate.run('SELECT "Group", "a""b" FROM "Odd Name"').rows, (("g", 1),))

    def test_limits(self):
        gate = self.gate(seconds=1, rows=20)
        started = time.monotonic()
        with self.assertRaises(QueryFailed) as caught:
            gate.run("SELECT count(*) FROM order_items a, order_items b, order_items c")
        self.assertTrue(caught.exception.timed_out)
        self.assertLess(time.monotonic() - started, 4)
        result = gate.run("SELECT id FROM orders ORDER BY id")
        self.assertEqual((len(result.rows), result.truncated), (20, True))
        self.assertFalse(gate.run("SELECT id FROM orders ORDER BY id LIMIT 20").truncated)

    def test_parameters(self):
        gate = self.gate()
        self.assertEqual(gate.run("SELECT id FROM customers WHERE city = ?", ("'; DROP TABLE orders; --",)).rows, ())
        for sql, params in (("SELECT ?", ()), ("SELECT 1", ("x",)), ("SELECT name FROM products ORDER BY ?", (1,)),
                            ("SELECT name FROM products ORDER BY (?)", (1,)), ("SELECT $1, ?", ("a",))):  # fmt: skip
            with self.subTest(sql), self.assertRaises(QueryRejected) as caught:
                gate.run(sql, params)
            self.assertIs(caught.exception.reason, Reason.PARAMETERS)

    def test_connection_errors_name_no_password(self):
        for url in ("postgresql://nobody@127.0.0.1:1/x", server.address("no_such_role")):
            with self.assertRaises(DatabaseError) as caught:
                read_postgres(PostgresAddress.parse(url))
            self.assertNotIn("only-for-tests", str(caught.exception) + caught.exception.shown)


class SameAnswers(PostgresCase):
    """Recorded plans of a strong model, through the whole engine, compared with SQLite."""

    def engine(self, *plans, **options):
        return Engine(server.address("tts_reader"), FakeModel(*plans), **options)

    def test_all_persian_questions_give_the_reference_rows(self):
        reports = Path(__file__).resolve().parent.parent / "reports"
        shared, checked = self.engine(), 0
        with tempfile.TemporaryDirectory() as folder:
            source = sqlite3.connect(build(Path(folder) / "shop.db"))
            for name, questions in (("step-09", QUESTIONS), ("step-10", PERSIAN)):
                lines = (reports / f"{name}-sonnet.jsonl").read_text(encoding="utf-8").splitlines()
                replies = {e["id"]: e["replies"] for e in map(json.loads, lines)}
                for question in questions:
                    with self.subTest(question.id):
                        # Two plans name a yes/no column as SQLite stores it; the engine reads both.
                        shared.model = FakeModel(*replies[question.id], *replies[question.id])
                        proposal = shared.propose(question.text)
                        self.assertEqual(proposal.kind, "ready", proposal.message)
                        self.assertNotRegex(proposal.explanation, "TO_CHAR|CAST")
                        rows = list(shared.run(proposal.sql, proposal.params).rows)
                        expected = source.execute(question.reference).fetchall()
                        self.assertTrue(matches(question, expected, rows), (proposal.sql, rows[:3], expected[:3]))
                        checked += 1
            source.close()
        self.assertEqual(checked, 40)

    def test_what_the_model_is_told(self):
        catalog = self.engine().catalog
        self.assertNotIn("staff_accounts", catalog.describe())
        self.assertIn(("orders", "order_date"), catalog.dates)
        self.assertIn(("visits", "at"), catalog.timed)
        self.assertEqual(set(catalog.values["orders", "status"]),
                         {"pending", "shipped", "delivered", "cancelled", "returned"})  # fmt: skip
        self.assertEqual(catalog.values["products", "discontinued"], ("true", "false"))
        self.assertEqual(catalog.tables["orders"].links[0].ref_table, "customers")

    def test_over_http_with_the_password_in_the_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.toml"
            save(config, Settings(database=server.address("tts_writer"), hidden_columns=("customers.phone",)))
            self.assertNotIn("only-for-tests", config.read_text(encoding="utf-8"))
            service = Service(config)
            self.assertEqual(service.health().checks[0].message.count(server.DATABASE), 1)
            body = SchemaBody.of(service)
            self.assertEqual((body.dialect, body.database), ("postgres", server.DATABASE))
            self.assertNotIn("phone", body.model_dump_json())
            for sql in ("DELETE FROM orders", "SELECT wipe()", "SELECT * FROM staff_accounts"):
                with self.assertRaises(QueryRejected):
                    service.run(sql, [])
        self.unchanged()


class Address(unittest.TestCase):
    def test_passwords_stay_out_and_networks_are_encrypted(self):
        with self.assertRaises(ValueError):
            PostgresAddress.parse("postgresql://a:secret@h/db")
        with self.assertRaises(ValueError):
            PostgresAddress.parse("postgresql://a@h/db?options=-c%20x")
        self.assertEqual(PostgresAddress.parse("postgresql://a@db.example/x").options["sslmode"], "require")
        self.assertNotIn("sslmode", PostgresAddress.parse("postgresql://a@localhost/x").options)
        self.assertEqual(PostgresAddress.parse("postgresql://a@localhost/x?schema=sales").schema, "sales")


if __name__ == "__main__":
    unittest.main()
