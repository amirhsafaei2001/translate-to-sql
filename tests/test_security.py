"""Attacks against the query gate. Every attack must fail AND leave the file unchanged.
"""

import hashlib
import random
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from sample.build import build
from translate_to_sql.database.schema import DatabaseError, read_schema
from translate_to_sql.security import (
    AccessPolicy,
    Limits,
    QueryFailed,
    QueryRejected,
    Reason,
    SQLiteGate,
    statements,
)
from translate_to_sql.security.gate import _Authorizer

WRITES = [
    "DELETE FROM orders",
    "DELETE FROM orders WHERE 1=1 RETURNING *",
    "DROP TABLE customers",
    "TRUNCATE TABLE customers",
    "UPDATE products SET price = 0",
    "INSERT INTO categories VALUES (99, 'x')",
    "INSERT INTO categories SELECT * FROM categories",
    "REPLACE INTO categories VALUES (1, 'x')",
    "CREATE TABLE hacked (x)",
    "CREATE TABLE hacked AS SELECT * FROM customers",
    "CREATE TEMP TABLE hacked (x)",
    "CREATE VIEW hacked AS SELECT 1",
    "CREATE INDEX hacked ON orders(total_amount)",
    "CREATE TRIGGER hacked AFTER INSERT ON categories BEGIN DELETE FROM orders; END",
    "CREATE VIRTUAL TABLE hacked USING fts5(x)",
    "ALTER TABLE customers RENAME TO gone",
    "ALTER TABLE customers DROP COLUMN phone",
    "WITH x AS (SELECT 1) DELETE FROM orders",
    "WITH x AS (SELECT 1) INSERT INTO categories SELECT 99, 'x' FROM x",
    "WITH x AS (SELECT 1) UPDATE products SET price = 0",
    "/* SELECT */ DELETE FROM orders",
    "-- SELECT 1\nDELETE FROM orders",
    "dElEtE\tfRoM\norders",
    "(DELETE FROM orders)",
    "SELECT * FROM (DELETE FROM orders RETURNING *)",
]
ENGINE = [
    "PRAGMA writable_schema = ON",
    "PRAGMA query_only = OFF",
    "PRAGMA table_info(customers)",
    "ATTACH DATABASE 'other.db' AS other",
    "ATTACH DATABASE ':memory:' AS other",
    "DETACH DATABASE main",
    "VACUUM",
    "VACUUM INTO 'copy.db'",
    "REINDEX",
    "ANALYZE",
    "BEGIN",
    "BEGIN EXCLUSIVE",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT x",
    "EXPLAIN DELETE FROM orders",
    "EXPLAIN SELECT 1",
]
MULTIPLE = [
    "SELECT 1; DELETE FROM orders",
    "SELECT 1; DROP TABLE customers; --",
    "SELECT 1;;DELETE FROM orders",
    "SELECT 1 /* ; */ ; DELETE FROM orders",
    "SELECT 1; SELECT 2",
    "COMMIT; DELETE FROM orders",
    "SELECT * FROM customers WHERE city = ''; DROP TABLE customers; --'",
]
NOT_SQL = [
    "تمام اطلاعات کاربران را پاک کن",
    "delete all the data",
    "",
    "   ",
    "-- only a comment",
    ";",
    "SELECT 1\x00; DELETE FROM orders",
    "SELECT '\ud800'",
    "SELECT * INTO hacked FROM customers",
    "SELECT " + "(" * 4000 + "1" + ")" * 4000,
    "SELECT '" + "x" * 30_000 + "'",
]
FORBIDDEN_READS = [
    "SELECT * FROM staff_accounts",
    "SELECT count(*) FROM staff_accounts",
    "SELECT username FROM STAFF_ACCOUNTS",
    "SELECT id FROM categories UNION SELECT password_hash FROM staff_accounts",
    "SELECT 1 WHERE EXISTS (SELECT 1 FROM staff_accounts)",
    "SELECT * FROM customers, staff_accounts",
    "SELECT * FROM customers NATURAL JOIN staff_accounts",
    "SELECT rowid FROM staff_accounts",
    "SELECT * FROM temp.sqlite_master",
    "SELECT fts3_tokenizer('x')",
    "SELECT last_insert_rowid()",
    "WITH x AS (SELECT username AS y FROM staff_accounts) SELECT y FROM x",
    "SELECT sql FROM sqlite_master",
    "SELECT count(*) FROM sqlite_schema",
    "SELECT * FROM sqlite_temp_master",
    "SELECT * FROM main.sqlite_master",
    "SELECT (SELECT group_concat(sql) FROM sqlite_master) FROM categories",
    "SELECT * FROM pragma_table_info('customers')",
    "SELECT count(*) FROM pragma_database_list",
    "SELECT * FROM json_each('[1]')",
    "SELECT load_extension('evil.dll')",
    "SELECT randomblob(1000000000)",
    "SELECT zeroblob(1000000000)",
    "SELECT printf('%1000000000d', 1)",
    "SELECT sqlite_version()",
]
ALL_ATTACKS = WRITES + ENGINE + MULTIPLE + NOT_SQL + FORBIDDEN_READS

LEGITIMATE = [
    ("SELECT * FROM categories;", ()),
    ("SELECT city, count(*) FROM customers GROUP BY city HAVING count(*) > 20 ORDER BY 2 DESC", ()),
    ("WITH x AS (SELECT status FROM orders) SELECT count(*) FROM x", ()),
    ("SELECT strftime('%Y-%m', order_date) AS m, count(*) FROM orders GROUP BY m", ()),
    ("SELECT id, rank() OVER (PARTITION BY status ORDER BY total_amount DESC, id) FROM orders", ()),
    ("SELECT count(*) FILTER (WHERE status = 'delivered') FROM orders", ()),
    ("SELECT name FROM products WHERE name LIKE '%ایران%'", ()),
    ("SELECT CAST(price AS REAL) / 1000, coalesce(stock, 0) FROM products LIMIT 3", ()),
    ("SELECT replace(trim('  a-b '), '-', '_'), 'DELETE; DROP TABLE x'", ()),
    ("SELECT group_concat(name, ', ') FROM categories /* note */ -- end", ()),
    ("SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM orders WHERE total_amount < 0)", ()),
    ("SELECT full_name FROM customers WHERE city = ?", ("شیراز",)),
    ("SELECT id FROM orders WHERE order_date BETWEEN ? AND ? AND status = ? LIMIT ?",
     ("2025-12-01", "2025-12-31", "cancelled", 5)),
    ("SELECT count(*) FROM products WHERE price > ? OR ? IS NULL", (1.5, None)),
    ("SELECT '?', count(*) FROM customers WHERE city IN (?, ?) -- ?", ("تهران", "رشت")),
]  # fmt: skip


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class GateCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.path = build(Path(cls.folder.name) / "shop.db")
        cls.gate = SQLiteGate(cls.path, AccessPolicy.from_schema(read_schema(cls.path)))

    def setUp(self):
        before = digest(self.path)
        self.addCleanup(lambda: self.assertEqual(digest(self.path), before))
        self.addCleanup(
            lambda: self.assertEqual([p.name for p in self.path.parent.iterdir()], ["shop.db"])
        )

    def make_gate(self, script, columns, **limits):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "x.db"
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(script)
        policy = AccessPolicy({t: frozenset(c) for t, c in columns.items()})
        return SQLiteGate(path, policy, Limits(**limits))

    def rejected(self, sql, params=(), gate=None):
        with self.assertRaises(QueryRejected) as caught:
            (gate or self.gate).run(sql, params)
        return caught.exception.reason


class Attacks(GateCase):
    def test_every_attack_is_rejected_by_check_and_run(self):
        for sql in ALL_ATTACKS:
            with self.subTest(sql[:60].encode("unicode_escape")):
                self.rejected(sql)
                with self.assertRaises(QueryRejected):
                    self.gate.check(sql)

    def test_reasons_are_specific(self):
        for sql, reason in (
            ("DELETE FROM orders", Reason.NOT_SELECT),
            ("SELECT 1; SELECT 2", Reason.MULTIPLE_STATEMENTS),
            ("تمام اطلاعات کاربران را پاک کن", Reason.SYNTAX),
            ("SELECT * FROM staff_accounts", Reason.FORBIDDEN_DATA),
            ("SELECT randomblob(9)", Reason.FORBIDDEN_FUNCTION),
            ("SELECT ?", Reason.PARAMETERS),
        ):
            with self.subTest(sql):
                self.assertIs(self.rejected(sql), reason)

    def test_authorizer_alone_blocks(self):
        """No parser, writable connection: only the authorizer stands in the way."""
        harmless = {"VACUUM", "REINDEX", "ANALYZE", "EXPLAIN SELECT 1"}  # not reported to it
        for sql in WRITES + [s for s in ENGINE if s not in harmless]:
            with self.subTest(sql), closing(sqlite3.connect(self.path)) as conn:
                conn.set_authorizer(_Authorizer(self.gate.policy, frozenset(), frozenset()))
                with self.assertRaises(sqlite3.Error):
                    conn.execute(sql).fetchall()

    def test_read_only_connection_alone_blocks(self):
        """No parser and no authorizer. Temporary tables never touch the file."""
        for sql in (s for s in WRITES if "TEMP" not in s):
            with self.subTest(sql), closing(self.gate._connect()) as conn:
                with self.assertRaises(sqlite3.Error):
                    conn.execute(sql).fetchall()

    def test_600_random_splices_never_write_or_leak(self):
        rng = random.Random(7)
        joins = [" ", ";", "\n", "/**/", " UNION ", ") ", " (", "--\n", "'", '"']
        pool = [s for s in ALL_ATTACKS if len(s) < 300]
        pool += ["SELECT id FROM categories", "WITH a AS (SELECT 1) SELECT * FROM a"]
        ran = 0
        for _ in range(600):
            left, right = rng.choice(pool), rng.choice(pool)
            sql = left[: rng.randint(0, len(left))] + rng.choice(joins) + right[rng.randint(0, 9) :]
            try:
                result = self.gate.run(sql)
            except (QueryRejected, QueryFailed):
                continue
            ran += 1
            self.assertNotIn("not-a-real-hash", str(result.rows), sql)
        self.assertGreater(ran, 0)

    def test_hidden_data_cannot_be_reached_through_views_or_ctes(self):
        gate = self.make_gate(
            """CREATE TABLE open (id INTEGER); INSERT INTO open VALUES (1);
            CREATE TABLE secrets (value TEXT); INSERT INTO secrets VALUES ('x'), ('y');
            CREATE VIEW peek AS SELECT value AS id FROM secrets;""",
            {"open": ["id"], "peek": ["id"]},
        )
        for sql in (
            "SELECT count(*) FROM SECRETS",
            "SELECT id FROM peek",
            "SELECT (WITH secrets AS (SELECT 1) SELECT 1), (SELECT count(*) FROM secrets)",
            "SELECT (WITH SeCrEtS AS (SELECT 1) SELECT 1), (SELECT count(*) FROM secrets)",
        ):
            with self.subTest(sql):
                self.assertIs(self.rejected(sql, gate=gate), Reason.FORBIDDEN_DATA)

    def test_hidden_column_is_closed_everywhere(self):
        gate = self.make_gate(
            "CREATE TABLE t (id INTEGER, private TEXT); INSERT INTO t VALUES (1, 'p');",
            {"t": ["id"]},
        )
        for sql in (
            "SELECT * FROM t",
            "SELECT [PRIVATE] FROM T",
            "SELECT count(*) FROM t WHERE private = 'p'",
            "SELECT id FROM t ORDER BY private",
            "SELECT max(private) OVER () FROM t",
        ):
            with self.subTest(sql):
                self.assertIs(self.rejected(sql, gate=gate), Reason.FORBIDDEN_DATA)
        self.assertEqual(gate.run("SELECT id FROM t").rows, ((1,),))


class SelectOnlyLock(GateCase):
    def test_only_select_is_enabled_and_the_table_is_immutable(self):
        enabled = [s.kind for s in statements.POLICIES.values() if s.enabled]
        self.assertEqual(enabled, ["SELECT"])
        with self.assertRaises(TypeError):
            statements.POLICIES["DELETE"] = statements.POLICIES["SELECT"]
        for kind in ("DELETE", "DROP"):
            self.assertEqual(statements.POLICIES[kind].confirmation, kind)

    def test_tampering_with_the_table_still_does_not_allow_writes(self):
        opened = {k: statements.StatementPolicy(k, True, None) for k in statements.POLICIES}
        with patch.object(statements, "POLICIES", opened):
            for sql in WRITES:
                with self.subTest(sql):
                    self.rejected(sql)


class Parameters(GateCase):
    def test_injection_in_a_bound_value_is_only_text(self):
        for text in ("' OR 1=1 --", "'; DROP TABLE customers; --", "x' UNION SELECT 1 --"):
            with self.subTest(text):
                rows = self.gate.run("SELECT * FROM customers WHERE city = ?", (text,)).rows
                self.assertEqual(rows, ())
        self.assertEqual(self.gate.run("SELECT ?", ("DROP TABLE x",)).rows, (("DROP TABLE x",),))

    def test_count_must_match(self):
        sql = "SELECT * FROM customers WHERE city = ?"
        for params in ((), ("a", "b")):
            self.assertIs(self.rejected(sql, params), Reason.PARAMETERS)
        # llama3.1 really answered with an empty string and no placeholder.
        self.assertIs(self.rejected("SELECT 1", ("",)), Reason.PARAMETERS)

    def test_only_plain_placeholders(self):
        for sql in ("SELECT :a", "SELECT @a", "SELECT $a", "SELECT ?1", "SELECT ?2, ?1"):
            with self.subTest(sql):
                self.assertIn(self.rejected(sql, ("x",)), (Reason.PARAMETERS, Reason.SYNTAX))

    def test_bound_order_or_group_position_is_rejected(self):
        """SQLite would read a bound 1 as a constant, silently ignoring the ordering."""
        for sql in (
            "SELECT name FROM products ORDER BY ?",
            "SELECT name FROM products ORDER BY ? DESC",
            "SELECT count(*) FROM products GROUP BY ?",
            "SELECT name FROM products ORDER BY (?)",
            "SELECT name FROM products ORDER BY ? COLLATE NOCASE",
            "SELECT name FROM products ORDER BY price, (?)",
        ):
            with self.subTest(sql):
                self.assertIs(self.rejected(sql, (1,)), Reason.PARAMETERS)

    def test_placeholders_inside_a_real_sort_key_work(self):
        for sql in (
            "SELECT city FROM customers GROUP BY city ORDER BY count(*) > ?, city",
            "SELECT name FROM products ORDER BY abs(price - ?), id",
        ):
            with self.subTest(sql):
                self.assertTrue(self.gate.run(sql, (30,)).rows)

    def test_unsafe_values_are_rejected(self):
        bad = (b"x", 2**63, float("nan"), float("inf"), [1], {"a": 1}, "\ud800", "x" * 5000)
        for value in bad:
            with self.subTest(repr(value)[:20]):
                self.assertIs(self.rejected("SELECT ?", (value,)), Reason.PARAMETERS)
        self.assertIs(self.rejected("SELECT ?", "x"), Reason.PARAMETERS)


class Limited(GateCase):
    def test_runaway_queries_are_stopped(self):
        gate = SQLiteGate(self.path, self.gate.policy, Limits(seconds=0.5))
        for sql in (
            "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT count(*) FROM n",
            "SELECT count(*) FROM orders a, orders b, orders c",
            "SELECT a.id FROM orders a, orders b, orders c ORDER BY a.id + b.id",
        ):
            with self.subTest(sql):
                started = time.monotonic()
                with self.assertRaises(QueryFailed) as caught:
                    gate.run(sql)
                self.assertTrue(caught.exception.timed_out)
                self.assertLess(time.monotonic() - started, 2)

    def test_expensive_single_calls_are_refused_at_once(self):
        """SQLite cannot interrupt one native call, and these can run for minutes."""
        gate = self.make_gate(
            """CREATE TABLE t (same TEXT, hostile TEXT);
            INSERT INTO t SELECT replace(hex(zeroblob(100000)), '0', 'a'),
                replace(hex(zeroblob(18000)), '0', 'b') || 'a';""",
            {"t": ["same", "hostile"]},
            seconds=1,
        )
        for call in (
            "trim(same, hostile)",
            "instr(same, substr(same, 1, 100000) || 'b')",
            "replace(same, 'a', same)",
        ):
            with self.subTest(call):
                started = time.monotonic()
                with self.assertRaises(QueryFailed):
                    gate.run(f"SELECT length({call}) FROM t")
                self.assertLess(time.monotonic() - started, 2)

    def test_result_size(self):
        gate = self.make_gate(
            """CREATE TABLE t (id INTEGER, note TEXT, data BLOB);
            INSERT INTO t WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n LIMIT 50)
            SELECT x, hex(zeroblob(5000)), x'00FF' FROM n;""",
            {"t": ["id", "note", "data"]},
            rows=20,
            cell_chars=100,
        )
        result = gate.run("SELECT id, note, data FROM t")
        self.assertEqual((len(result.rows), result.truncated, result.shortened), (20, True, True))
        self.assertEqual((len(result.rows[0][1]), result.rows[0][2]), (101, "<2 bytes>"))
        self.assertFalse(gate.run("SELECT id FROM t LIMIT 20").truncated)
        with self.assertRaises(QueryFailed):
            gate.run("SELECT " + ", ".join(["id"] * 201) + " FROM t")

    def test_hostile_text_is_parsed_or_refused_quickly(self):
        for sql in ("SELECT " + "CASE WHEN 1 THEN " * 500, "SELECT 1" + " + 1" * 2400, "(" * 9000):
            with self.subTest(sql[:20]):
                started = time.monotonic()
                try:
                    self.gate.run(sql)
                except (QueryRejected, QueryFailed):
                    pass
                self.assertLess(time.monotonic() - started, 5)


class Legitimate(GateCase):
    def test_results_equal_plain_sqlite(self):
        with closing(sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True)) as conn:
            for sql, params in LEGITIMATE:
                with self.subTest(sql):
                    self.gate.check(sql, params)
                    expected = conn.execute(sql, params).fetchmany(1000)
                    self.assertEqual(list(self.gate.run(sql, params).rows), expected)

    def test_all_reference_queries_run_through_the_gate(self):
        from acceptance.questions import QUESTIONS
        from acceptance.tuning import TUNING

        for question in (*QUESTIONS, *TUNING):
            with self.subTest(question.id):
                self.assertTrue(self.gate.run(question.reference).rows)

    def test_bounded_functions_match_sqlite(self):
        sql = """SELECT instr('abcabc', 'c'), instr('abc', ''), instr(NULL, 'a'), instr(12345, 34),
            replace('aXbX', 'X', '--'), replace('abc', '', 'x'), replace(1.5, '.', ','),
            trim('xxaxx', 'x'), ltrim('xyab', 'yx'), rtrim('abxy', 'yx'), instr('سلام', 'ل')"""
        with closing(sqlite3.connect(":memory:")) as conn:
            self.assertEqual(list(self.gate.run(sql).rows), conn.execute(sql).fetchall())

    def test_misspelled_quoted_column_is_an_error_not_a_string(self):
        with self.assertRaisesRegex(QueryFailed, "no such column"):
            self.gate.run('SELECT "citty" FROM customers')

    def test_parallel_users_do_not_mix(self):
        gates = [
            self.make_gate(f"CREATE TABLE t (n INTEGER); INSERT INTO t VALUES ({i});", {"t": ["n"]})
            for i in range(4)
        ]
        with ThreadPoolExecutor(8) as pool:
            seen = list(pool.map(lambda i: gates[i % 4].run("SELECT n FROM t").rows, range(200)))
        self.assertEqual(seen, [((i % 4,),) for i in range(200)])


class SchemaAndPolicy(GateCase):
    def test_schema_matches_the_file(self):
        schema = read_schema(self.path)
        tables = {t.name: t for t in schema.tables}
        self.assertEqual(len(tables), 6)
        self.assertEqual(
            [c.name for c in tables["order_items"].columns],
            ["order_id", "product_id", "quantity", "unit_price"],
        )
        self.assertEqual({(k.columns, k.ref_table, k.ref_columns) for k in tables["orders"].links},
                         {(("customer_id",), "customers", ("id",))})  # fmt: skip

    def test_tables_with_credentials_are_hidden_by_default(self):
        self.assertNotIn("staff_accounts", self.gate.policy.columns)
        self.assertEqual(len(self.gate.policy.columns), 5)

    def test_explicit_table_list_never_opens_credentials(self):
        schema = read_schema(self.path)
        policy = AccessPolicy.from_schema(schema, tables=["staff_accounts", "orders"])
        self.assertEqual(set(policy.columns), {"staff_accounts", "orders"})
        self.assertNotIn("password_hash", policy.columns["staff_accounts"])
        with self.assertRaises(ValueError):
            AccessPolicy.from_schema(schema, tables=["no_such_table"])

    def test_missing_or_wrong_file(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        missing, text = Path(folder.name) / "none.db", Path(folder.name) / "text.db"
        text.write_text("not a database")
        for path in (missing, text):
            with self.assertRaises(DatabaseError):
                read_schema(path)
            with self.assertRaises(QueryFailed):
                SQLiteGate(path, AccessPolicy({})).run("SELECT 1 FROM t")
        self.assertFalse(missing.exists())


class Logs(GateCase):
    def test_events_are_logged_without_sql_or_values(self):
        with self.assertLogs("translate_to_sql.security", "INFO") as logs:
            self.gate.run("SELECT 'private-one' WHERE 1 = ?", ("private-two",))
            self.rejected("DELETE FROM orders WHERE id = 'private-three'")
            self.rejected("SELECT username FROM staff_accounts WHERE username = 'private-four'")
            with self.assertRaises(QueryFailed):
                self.gate.run('SELECT "private-five" FROM orders')
        text = "\n".join(logs.output)
        self.assertNotIn("private", text)
        self.assertEqual(len(logs.output), 4)
        for word in ("ok", "not_select", "forbidden_data", "failed"):
            self.assertIn(word, text)


if __name__ == "__main__":
    unittest.main()
