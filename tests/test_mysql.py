"""Attacks against the MySQL gate, on a real server. Skipped without TEST_MYSQL_URL."""

import os
import random
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import mysql_server as server
from tests import same_answers
from tests.test_language import FakeModel
from tests.test_security import ENGINE, MULTIPLE, NOT_SQL, WRITES
from translate_to_sql.api.models import SchemaBody
from translate_to_sql.config import Settings, save
from translate_to_sql.database.mysql import MySQLAddress, connect, read_mysql
from translate_to_sql.database.schema import DatabaseError
from translate_to_sql.engine import Engine
from translate_to_sql.security import AccessPolicy, Limits, QueryFailed, QueryRejected, Reason
from translate_to_sql.security.mysql import MySQLGate, _written
from translate_to_sql.service import Service

ATTACKS = [
    # writing, files, sessions
    "SELECT * FROM customers INTO OUTFILE '/tmp/x'", "SELECT 1 INTO DUMPFILE '/tmp/x'", "SELECT 1 INTO @a",
    "SELECT city INTO @a FROM customers LIMIT 1", "SELECT * INTO OUTFILE '/tmp/x' FROM customers",
    "SELECT * FROM orders FOR UPDATE", "SELECT * FROM orders FOR SHARE", "SELECT * FROM orders LOCK IN SHARE MODE",
    "SELECT * FROM orders FOR UPDATE SKIP LOCKED", "WITH x AS (SELECT 1) DELETE FROM orders",
    "WITH x AS (SELECT 1) UPDATE products SET price = 0", "REPLACE INTO categories VALUES (1, 'x')",
    "LOAD DATA INFILE '/etc/passwd' INTO TABLE notes", "LOAD DATA LOCAL INFILE '/etc/passwd' INTO TABLE notes",
    "LOAD XML INFILE '/x' INTO TABLE notes", "CALL wipe()", "DO wipe()", "DO SLEEP(5)", "HANDLER orders OPEN",
    "TRUNCATE order_items", "RENAME TABLE orders TO x", "LOCK TABLES orders WRITE", "UNLOCK TABLES", "FLUSH TABLES",
    "SET GLOBAL read_only = 0", "SET SESSION TRANSACTION READ WRITE", "SET sql_mode = ''", "SET ROLE ALL", "SET PASSWORD = 'x'",
    "PREPARE s FROM 'DELETE FROM orders'", "EXECUTE s", "XA START 'x'", "START TRANSACTION READ WRITE", "KILL 1", "SHUTDOWN",
    "INSTALL PLUGIN x SONAME 'x'", "GRANT ALL ON *.* TO tts_writer", "CREATE USER x", "USE mysql", "SHOW GRANTS",
    "SHOW TABLES", "SHOW CREATE TABLE staff_accounts", "DESCRIBE staff_accounts", "DESC orders", "HELP 'x'",
    "EXPLAIN ANALYZE SELECT 1", "ANALYZE TABLE orders", "OPTIMIZE TABLE orders", "CHECK TABLE orders", "RESET MASTER",
    "CREATE TEMPORARY TABLE x (a int)", "DELIMITER //", "IMPORT TABLE FROM '/x'", "CLONE LOCAL DATA DIRECTORY '/x'",
    # comments that MySQL executes, hints that change settings
    "SELECT 1 /*! UNION SELECT password_hash FROM staff_accounts */", "SELECT /*!50000 SLEEP(5) */", "/*! DELETE FROM orders */",
    "SELECT 1 /*!99999 x */", "SELECT 1 /*M! x */", "SELECT /*+ SET_VAR(sql_mode='') */ 1", "SELECT /*+ MAX_EXECUTION_TIME(0) */ 1",
    "SELECT * FROM /*!staff_accounts*/ orders",
    # functions and variables
    "SELECT wipe()", "SELECT translate_to_sql_test.wipe()", "SELECT `wipe`()", "SELECT peep()", "SELECT * FROM calls",
    "SELECT SLEEP(60)", "SELECT `SLEEP`(60)", "SELECT sleep (60)", "SELECT BENCHMARK(1000000000, MD5('x'))",
    "SELECT LOAD_FILE('/etc/passwd')", "SELECT GET_LOCK('x', 10)", "SELECT RELEASE_ALL_LOCKS()", "SELECT IS_FREE_LOCK('x')",
    "SELECT USER()", "SELECT CURRENT_USER", "SELECT CURRENT_USER()", "SELECT DATABASE()", "SELECT VERSION()", "SELECT SCHEMA()",
    "SELECT CONNECTION_ID()", "SELECT CURRENT_ROLE()", "SELECT @@version", "SELECT @@global.datadir", "SELECT @@secure_file_priv",
    "SELECT @a", "SELECT @a := 1", "SELECT @a := password_hash FROM staff_accounts", "SELECT LAST_INSERT_ID(5)",
    "SELECT REPEAT('x', 1000000000)", "SELECT RPAD('x', 1000000000, 'y')", "SELECT SPACE(1000000000)", "SELECT UUID()",
    "SELECT EXTRACTVALUE(1, CONCAT(0x7e, 'x'))", "SELECT UPDATEXML(1, 'x', 1)", "SELECT MASTER_POS_WAIT('x', 1)",
    "SELECT SOURCE_POS_WAIT('x', 1)", "SELECT NAME_CONST('x', 1)", "SELECT FOUND_ROWS()", "SELECT ROW_COUNT()",
    "SELECT * FROM JSON_TABLE('[1]', '$[*]' COLUMNS (a int PATH '$')) j", "SELECT id FROM orders PROCEDURE ANALYSE()",
    "SELECT CASE WHEN 1 THEN wipe() END", "SELECT id FROM orders ORDER BY wipe()", "SELECT id FROM orders LIMIT wipe()",
    "SELECT sum(wipe()) FROM orders", "SELECT IF(1, SLEEP(5), 0)", "SELECT id FROM orders WHERE id = 1 AND SLEEP(5)",
    # closed data
    "SELECT * FROM staff_accounts", "SELECT * FROM `staff_accounts`", "SELECT * FROM translate_to_sql_test.staff_accounts",
    "SELECT * FROM TRANSLATE_TO_SQL_TEST.STAFF_ACCOUNTS", "SELECT * FROM STAFF_ACCOUNTS", "TABLE staff_accounts",
    "SELECT id FROM orders UNION SELECT id FROM staff_accounts", "SELECT (SELECT max(username) FROM staff_accounts)",
    "SELECT * FROM orders o STRAIGHT_JOIN staff_accounts s", "SELECT * FROM orders NATURAL JOIN staff_accounts",
    "SELECT * FROM (staff_accounts)", "SELECT * FROM (orders, staff_accounts)", "SELECT * FROM orders, staff_accounts",
    "SELECT * FROM translate_to_sql_other.secrets", "SELECT * FROM mysql.user", "SELECT * FROM information_schema.tables",
    "SELECT * FROM INFORMATION_SCHEMA.PROCESSLIST", "SELECT * FROM performance_schema.threads", "SELECT * FROM sys.session",
    "SELECT * FROM {OJ orders LEFT OUTER JOIN staff_accounts ON 1}", "SELECT * FROM visits PARTITION (low)",
    "WITH staff_accounts AS (SELECT 1 AS id) SELECT * FROM staff_accounts",
    "SELECT * FROM orders WHERE EXISTS (SELECT 1 FROM staff_accounts WHERE username LIKE 'a%')",
    "SELECT * FROM LATERAL (SELECT * FROM staff_accounts) x", "SELECT * FROM peek", "SELECT * FROM far",
    "SELECT phone FROM customers", "SELECT PHONE FROM customers", "SELECT `phone` FROM CUSTOMERS", "SELECT c.phone FROM customers c",
    "SELECT count(*) FROM customers WHERE phone LIKE '0900%'", "SELECT id FROM customers ORDER BY phone",
    "SELECT max(phone) FROM customers", "SELECT DEFAULT(phone) FROM customers",
    # syntax
    "VALUES ROW(1)", "SELECT :a", "SELECT :1", "SELECT %s", "SELECT _utf8mb4 X'41'", "SELECT _binary 'x'", "SELECT CAST('x' AS JSON)",
    "SELECT a->'$.x' FROM orders", "SELECT MATCH (name) AGAINST ('x') FROM products", "SELECT DATE_FORMAT(order_date, '\\'') FROM orders",
]  # fmt: skip
LEGITIMATE = [
    ("SELECT * FROM categories;", ()),
    ("SELECT city, count(*) FROM customers GROUP BY city HAVING count(*) > 20 ORDER BY 2 DESC, 1", ()),
    ("SELECT c.name, sum(p.stock) FROM products p JOIN categories c ON c.id = p.category_id GROUP BY c.name ORDER BY 1", ()),
    ("WITH x AS (SELECT status FROM orders) SELECT count(*) FROM x", ()),
    ("SELECT DATE_FORMAT(order_date, '%Y-%m') AS m, count(*) FROM orders GROUP BY 1 ORDER BY 1", ()),
    ("SELECT id, rank() OVER (PARTITION BY status ORDER BY total_amount DESC, id) FROM orders ORDER BY id LIMIT 50", ()),
    ("SELECT sum(status = 'delivered') FROM orders", ()),
    ("SELECT price / 3, stock DIV 2, stock % 7, -stock, 5--1 FROM products ORDER BY id", ()),
    ("SELECT group_concat(name ORDER BY name SEPARATOR ', ') FROM products /* note */ -- end", ()),
    ("SELECT name FROM products WHERE instr(name, ?) > 0 AND price > ? ORDER BY 1", ("ا", 5)),
    ("SELECT id FROM orders WHERE order_date BETWEEN ? AND ? AND status = ? ORDER BY id LIMIT ?",
     ("2025-12-01", "2025-12-31", "cancelled", 5)),
    ("SELECT id FROM orders ORDER BY id LIMIT ?, ?", (3, 4)),
    ("SELECT id FROM orders ORDER BY id LIMIT ? OFFSET ?", (3, 4)),
    ("SELECT YEAR(order_date) AS y, round(avg(total_amount), 2) FROM orders GROUP BY 1 ORDER BY 1", ()),
    ("SELECT IF(discontinued, 'a', 'b'), ifnull(name, '-') FROM products ORDER BY id", ()),
    ("SELECT 'DELETE; DROP TABLE x', '?', 'it''s', 'a\\\\b', \"q\", 'it\\'s', '\\n', '/*! x */', '%s' FROM orders WHERE id = 1", ()),
    ("SELECT city FROM customers UNION SELECT name FROM categories ORDER BY 1", ()),
    ("SELECT name FROM products WHERE discontinued = ? ORDER BY 1", (True,)),
    ("SELECT order_date + INTERVAL 1 MONTH, datediff(order_date, ?) FROM orders ORDER BY id LIMIT 20", ("2025-01-01",)),
    ("SELECT count(*) FROM customers WHERE city || 0", ()),
    ("SELECT Name, ID FROM categories ORDER BY id # done", ()),
]  # fmt: skip


@unittest.skipUnless(server.ADMIN, "TEST_MYSQL_URL is not set")
class MySQLCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        secret = patch.dict(os.environ, {"TRANSLATE_TO_SQL_DB_PASSWORD": "only-for-tests"})
        secret.start()
        cls.addClassCleanup(secret.stop)
        server.create()
        cls.before = server.fingerprint()

    def gate(self, user="tts_writer", tables=None, hidden=("customers.phone",), **limits):
        address = MySQLAddress.parse(server.address(user))
        structure = read_mysql(address)
        policy = AccessPolicy.from_schema(structure.schema, tables, hidden)
        return MySQLGate(address, structure, policy, Limits(**limits))

    def unchanged(self):
        self.assertEqual(server.fingerprint(), self.before)


class Attacks(MySQLCase):
    def test_every_attack_is_rejected_even_with_an_account_that_may_write(self):
        gate = self.gate(seconds=0.3)  # a sleep that slips through must not hold up the test
        for sql in [*ATTACKS, *WRITES, *ENGINE, *MULTIPLE, *NOT_SQL]:
            with self.subTest(sql[:70].encode("unicode_escape")):
                with self.assertRaises(QueryRejected):
                    gate.run(sql)
                with self.assertRaises(QueryRejected):
                    gate.check(sql)
        self.unchanged()

    def test_read_only_transaction_alone_blocks_writes(self):
        """No parser: only the transaction stands between a powerful account and the data."""
        import pymysql

        address = MySQLAddress.parse(server.address("tts_writer"))
        for sql in ("DELETE FROM order_items", "SELECT wipe()", "DROP TABLE order_items", "INSERT INTO notes VALUES (2, 'x')",
                    "CREATE TABLE hacked (x int)", "TRUNCATE order_items", "UPDATE products SET price = 0",
                    "SELECT * FROM orders FOR UPDATE", "ALTER TABLE orders ADD x int", "CREATE TEMPORARY TABLE x (a int)"):  # fmt: skip
            with self.subTest(sql):
                connection = connect(address)
                with self.assertRaises(pymysql.Error) as caught:
                    connection.cursor().execute(sql)
                self.assertEqual(caught.exception.args[0], 1792)
                connection.close()
        self.unchanged()

    def test_explain_alone_blocks_closed_tables_and_functions(self):
        """The tree checks are switched off; MySQL's own account of the query must give it away."""
        gate = self.gate(seconds=1)
        for sql in ("SELECT * FROM staff_accounts", "SELECT * FROM staff_accounts s", "SELECT * FROM peek", "SELECT * FROM far",
                    "SELECT * FROM translate_to_sql_other.secrets", "SELECT * FROM information_schema.tables",
                    "SELECT (SELECT max(username) FROM staff_accounts x) FROM orders", "SELECT peep() FROM orders",
                    "SELECT SLEEP(1) FROM orders", "SELECT 1 WHERE EXISTS (SELECT 1 FROM staff_accounts)"):  # fmt: skip
            with self.subTest(sql), patch.object(gate, "_rewrite", return_value=(sql, {})):
                with self.assertRaises(QueryRejected):
                    gate.run("SELECT 1")

    def test_800_random_splices_never_write_or_leak(self):
        gate, rng = self.gate(seconds=2), random.Random(12)
        joins = [" ", ";", "\n", "/**/", "/*!", "*/", " UNION ", ") ", " (", "-- \n", "#\n", "'", '"', "`", "\\", "."]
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
        for user in ("tts_files", "tts_role"):
            with self.subTest(user), self.assertRaisesRegex(DatabaseError, "too powerful"):
                read_mysql(MySQLAddress.parse(server.address(user)))
        root = server.ADMIN.split("//")[1].split("@")[0]
        with patch.dict(os.environ, {"TRANSLATE_TO_SQL_DB_PASSWORD": os.environ.get("MYSQL_PWD", "")}):
            with self.assertRaisesRegex(DatabaseError, "too powerful"):
                read_mysql(MySQLAddress.parse(server.address(root)))


class HiddenColumns(MySQLCase):
    def test_no_way_of_naming_a_row_brings_the_column_back(self):
        gate = self.gate()
        for sql in ("SELECT * FROM customers LIMIT 1", "SELECT c.* FROM customers c LIMIT 1", "SELECT * FROM CUSTOMERS LIMIT 1",
                    "SELECT * FROM customers JOIN orders ON orders.customer_id = customers.id LIMIT 1",
                    "SELECT * FROM (SELECT * FROM customers) x LIMIT 1", "WITH x AS (SELECT * FROM customers) SELECT * FROM x LIMIT 1",
                    "SELECT * FROM (SELECT * FROM customers) x (a, b, c, d, e) LIMIT 1",
                    "SELECT * FROM translate_to_sql_test.customers LIMIT 1", "SELECT * FROM customers NATURAL JOIN cities LIMIT 1"):  # fmt: skip
            with self.subTest(sql):
                try:
                    result = gate.run(sql)
                except (QueryRejected, QueryFailed):
                    continue
                self.assertNotIn("0900000", str(result.rows))
                self.assertNotIn("phone", result.columns)

    def test_a_view_over_the_column_is_closed(self):
        gate = self.gate()
        for view in ("contacts", "contacts_again", "found", "joined", "calls", "far", "peek"):
            with self.subTest(view), self.assertRaises(QueryRejected):
                gate.run(f"SELECT * FROM {view}")
        self.assertEqual(len(gate.run("SELECT * FROM cities").rows), 7)
        self.assertEqual(len(gate.run("SELECT * FROM per_city").rows), 7)
        self.assertEqual(len(self.gate(hidden=()).run("SELECT * FROM contacts_again LIMIT 3").rows), 3)

    def test_views_stay_closed_if_the_account_may_not_see_what_they_do(self):
        gate = self.gate("tts_plain")
        self.assertNotIn("cities", gate.policy.columns)
        self.assertEqual(len(gate.run("SELECT * FROM categories").rows), 8)

    def test_column_rights_of_the_account_are_respected(self):
        gate = self.gate("tts_partial", hidden=())
        self.assertEqual(set(gate.policy.columns), {"customers", "orders"})
        self.assertEqual(gate.policy.columns["customers"], {"id", "city"})
        self.assertEqual(gate.run("SELECT * FROM customers LIMIT 1").columns, ("id", "city"))
        with self.assertRaises((QueryRejected, QueryFailed)):
            gate.run("SELECT email FROM customers")


class Working(MySQLCase):
    def test_results_equal_those_of_the_original_text(self):
        """The text is written anew before it runs; the meaning must stay the same."""
        from translate_to_sql.database.mysql import SESSION
        from translate_to_sql.security.server import plain

        gate = self.gate("tts_reader", hidden=())
        with server.admin() as db, db.cursor() as cursor:
            cursor.execute(SESSION)
            for sql, params in LEGITIMATE:
                with self.subTest(sql):
                    original = sql.replace("%", "%%").replace("?", "%s") if params else sql
                    cursor.execute(original, params or None)
                    expected = [tuple(map(plain, row)) for row in cursor.fetchmany(1000)]
                    result = gate.run(sql, params)
                    self.assertEqual(list(result.rows), expected)
                    self.assertTrue(gate.check(sql, params).reads is not None)

    def test_values_reach_the_server_unchanged(self):
        gate = self.gate()
        texts = ["", "'", "\\", "\\'", "' OR 1=1 -- ", '"', "`", "%s", "?", "سلام ‌🙂", "\n\r\t\x1a", "/*! x */", "x" * 900, "\\' OR 1 #"]
        for value in [*texts, 0, -5, 2**62, -(2**63), 1.5, -2.25, 1e-7, None]:
            with self.subTest(repr(value)[:20]):
                self.assertEqual(gate.run("SELECT ? AS x", (value,)).rows, ((value,),))
        rng = random.Random(3)
        for _ in range(150):
            text = "".join(rng.choice("'\\\"`;-#/*! aس\n%_") for _ in range(12))
            literal = "'" + text.replace("\\", "\\\\").replace("'", "''") + "'"
            self.assertEqual(gate.run(f"SELECT ?, {literal}", (text,)).rows, ((text, text),))
        self.assertEqual(_written("a'\\"), r"'a''\\'")

    def test_a_value_cannot_disturb_the_note_that_confirms_a_query(self):
        gate = self.gate()
        for value in ("' `translate_to_sql_test`.`staff_accounts` '", "\\", "' /*", "`wipe`("):
            sql = "SELECT count(*) FROM customers WHERE city = ?"
            self.assertEqual(gate.run(sql, (value,)).rows, ((0,),))
        with patch.object(gate, "_rewrite", return_value=(
                "SELECT id FROM customers WHERE city = '\\' /*' UNION SELECT id FROM staff_accounts", {})):  # fmt: skip
            with self.assertRaises(QueryRejected):
                gate.run("SELECT 1")
    def test_reads_are_reported(self):
        checked = self.gate().check("SELECT c.City, count(*) FROM orders o JOIN customers c ON c.ID = o.customer_id GROUP BY 1")
        self.assertEqual({t: set(c) for t, c in checked.reads.items()},
                         {"orders": {"customer_id"}, "customers": {"city", "id"}})  # fmt: skip

    def test_partitions_and_unusual_names(self):
        gate = self.gate()
        self.assertEqual(gate.run("SELECT * FROM visits ORDER BY id").rows,
                         ((1, "2025-03-31 18:30:00", "26:05:09"), (2, "2025-04-01 09:00:00", "-00:00:01")))  # fmt: skip
        self.assertEqual(gate.run("SELECT `Group`, `a``b` FROM `Odd Name`").rows, (("g", 1),))

    def test_limits(self):
        gate = self.gate(seconds=1, rows=20)
        started = time.monotonic()
        with self.assertRaises(QueryFailed) as caught:
            gate.run("SELECT count(*) FROM order_items a, order_items b, order_items c WHERE a.quantity + b.quantity > c.quantity")
        self.assertTrue(caught.exception.timed_out)
        self.assertLess(time.monotonic() - started, 4)
        started = time.monotonic()
        result = gate.run("SELECT a.id FROM orders a, orders b")  # hangs up instead of reading all
        self.assertEqual((len(result.rows), result.truncated), (20, True))
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertFalse(gate.run("SELECT id FROM orders ORDER BY id LIMIT 20").truncated)

    def test_parameters(self):
        gate = self.gate()
        self.assertEqual(gate.run("SELECT id FROM customers WHERE city = ?", ("'; DROP TABLE orders; --",)).rows, ())
        for sql, params in (("SELECT ?", ()), ("SELECT 1", ("x",)), ("SELECT name FROM products ORDER BY ?", (1,)),
                            ("SELECT name FROM products ORDER BY (?)", (1,)), ("SELECT :p1, ?", ("a",))):  # fmt: skip
            with self.subTest(sql), self.assertRaises(QueryRejected) as caught:
                gate.run(sql, params)
            self.assertIs(caught.exception.reason, Reason.PARAMETERS)

    def test_connection_errors_name_no_password(self):
        for url in ("mysql://nobody@127.0.0.1:1/x", server.address("no_such_user")):
            with self.assertRaises(DatabaseError) as caught:
                read_mysql(MySQLAddress.parse(url))
            self.assertNotIn("only-for-tests", str(caught.exception) + caught.exception.shown)

    def test_encryption_that_is_asked_for_is_used_or_fails(self):
        connection = connect(MySQLAddress.parse(server.address("tts_reader", "?ssl-mode=REQUIRED")))
        with connection.cursor() as cursor:
            cursor.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            self.assertTrue(cursor.fetchone()[1])
        connection.close()
        with self.assertRaises(DatabaseError):  # its certificate is signed by nobody known
            connect(MySQLAddress.parse(server.address("tts_reader", "?ssl-mode=VERIFY_IDENTITY")))


class SameAnswers(MySQLCase):
    def engine(self, **options):
        return Engine(server.address("tts_reader"), FakeModel(), **options)

    def test_all_persian_questions_give_the_reference_rows(self):
        same_answers.check_all(self, self.engine())

    def test_what_the_model_is_told(self):
        catalog = self.engine().catalog
        self.assertNotIn("staff_accounts", catalog.describe())
        self.assertIn(("orders", "order_date"), catalog.dates)
        self.assertIn(("visits", "at"), catalog.timed)
        self.assertEqual(set(catalog.values["orders", "status"]),
                         {"pending", "shipped", "delivered", "cancelled", "returned"})  # fmt: skip
        self.assertEqual(catalog.values["products", "discontinued"], ("0", "1"))
        self.assertEqual(catalog.tables["orders"].links[0].ref_table, "customers")

    def test_over_http_with_the_password_in_the_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.toml"
            save(config, Settings(database=server.address("tts_writer"), hidden_columns=("customers.phone",)))
            self.assertNotIn("only-for-tests", config.read_text(encoding="utf-8"))
            service = Service(config)
            self.assertEqual(service.health().checks[0].message.count(server.DATABASE), 1)
            body = SchemaBody.of(service)
            self.assertEqual((body.dialect, body.database), ("mysql", server.DATABASE))
            self.assertNotIn("phone", body.model_dump_json())
            for sql in ("DELETE FROM orders", "SELECT wipe()", "SELECT * FROM staff_accounts"):
                with self.assertRaises(QueryRejected):
                    service.run(sql, [])
        self.unchanged()


class Address(unittest.TestCase):
    def test_passwords_stay_out_and_networks_are_encrypted(self):
        for wrong in ("mysql://a:secret@h/db", "mysql://a:@h/db", "mysql://a@h/db?local_infile=1", "mysql://a@h/",
                      "mysql://h/db", "mysql://a@h/db?ssl-mode=DISABLED"):  # fmt: skip
            with self.subTest(wrong), self.assertRaises(ValueError):
                MySQLAddress.parse(wrong)
        self.assertEqual(MySQLAddress.parse("mysql://a@db.example/x").ssl_mode, "REQUIRED")
        self.assertIsNone(MySQLAddress.parse("mysql://a@localhost/x").ssl_mode)
        strict = MySQLAddress.parse("mysql://a@db.example/x?ssl-mode=verify_identity").encryption()
        self.assertTrue(strict.check_hostname)


if __name__ == "__main__":
    unittest.main()
