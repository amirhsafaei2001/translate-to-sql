"""A MySQL copy of the sample shop, for tests.

Set TEST_MYSQL_URL to a server that may be changed freely, with an administrator and no password
in the address (use MYSQL_PWD), such as mysql://root@127.0.0.1:5598/
"""

import functools
import hashlib
import os
import sqlite3
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from sample.build import build

ADMIN = os.environ.get("TEST_MYSQL_URL")
DATABASE = "translate_to_sql_test"
OTHER = "translate_to_sql_other"
TYPES = {"INTEGER": "int", "TEXT": "varchar(200)"}
BETTER = {("customers", "registered_on"): "date", ("orders", "order_date"): "date",
          ("orders", "total_amount"): "bigint", ("products", "price"): "decimal(12,2)",
          ("orders", "status"): "enum('pending','shipped','delivered','cancelled','returned')",
          ("products", "discontinued"): "boolean"}  # fmt: skip


def address(user: str, extra: str = "") -> str:
    return f"mysql://{user}@{ADMIN.split('@')[1].split('/')[0]}/{DATABASE}{extra}"


def admin(database: str | None = DATABASE):
    import pymysql

    parts = urlsplit(ADMIN)
    return pymysql.connect(
        host=parts.hostname, port=parts.port or 3306, user=parts.username, database=database,
        password=os.environ.get("MYSQL_PWD", ""), autocommit=True, charset="utf8mb4",
    )  # fmt: skip


@functools.cache  # the tests prove that they change nothing, so once is enough
def create() -> None:
    with admin(None) as server, server.cursor() as run, tempfile.TemporaryDirectory() as folder:
        for name in (DATABASE, OTHER):
            run.execute(f"DROP DATABASE IF EXISTS {name}")
            run.execute(f"CREATE DATABASE {name} CHARACTER SET utf8mb4")
        run.execute(f"USE {DATABASE}")
        source = sqlite3.connect(build(Path(folder) / "shop.db"))
        for (table,) in source.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid").fetchall():
            info = source.execute(f"PRAGMA table_info({table})").fetchall()
            links = source.execute(f"PRAGMA foreign_key_list({table})").fetchall()
            keys = ", ".join(c[1] for c in sorted(info, key=lambda c: c[5]) if c[5])
            parts = [f"{c[1]} {BETTER.get((table, c[1]), TYPES[c[2]])}{' NOT NULL' if c[3] else ''}" for c in info]
            parts += [f"PRIMARY KEY ({keys})"] + [f"FOREIGN KEY ({k[3]}) REFERENCES {k[2]} ({k[4]})" for k in links]
            run.execute(f"CREATE TABLE {table} ({', '.join(parts)})")
            rows = source.execute(f"SELECT * FROM {table}").fetchall()
            run.executemany(f"INSERT INTO {table} VALUES ({', '.join(['%s'] * len(info))})", rows)
        source.close()
        for statement in (
            "CREATE VIEW peek AS SELECT password_hash AS id FROM staff_accounts",
            "CREATE VIEW contacts AS SELECT id, phone AS number FROM customers",
            "CREATE VIEW contacts_again AS SELECT x.number AS n FROM contacts x",
            "CREATE VIEW found AS SELECT id FROM customers WHERE phone LIKE '%1'",
            "CREATE VIEW joined AS SELECT c.id, c.phone AS p FROM orders o JOIN customers c ON c.id = o.customer_id",
            f"CREATE TABLE {OTHER}.secrets (x text)", f"INSERT INTO {OTHER}.secrets VALUES ('s')",
            f"CREATE VIEW far AS SELECT x FROM {OTHER}.secrets",
            "CREATE VIEW cities AS SELECT DISTINCT city FROM customers",
            "CREATE VIEW per_city AS SELECT c.city, count(*) AS n FROM customers c GROUP BY c.city",
            "CREATE TABLE visits (id int, at datetime, spent time) PARTITION BY RANGE (id) (PARTITION low VALUES LESS THAN (100))",
            "INSERT INTO visits VALUES (1, '2025-03-31 18:30', '26:05:09'), (2, '2025-04-01 09:00', '-00:00:01')",
            "CREATE TABLE notes (id int, body longtext) ENGINE = MyISAM", "INSERT INTO notes VALUES (1, 'a\\\\b')",
            "CREATE TABLE `Odd Name` (`Group` text, `a``b` int)", "INSERT INTO `Odd Name` VALUES ('g', 1)",
            "CREATE FUNCTION wipe() RETURNS int MODIFIES SQL DATA DETERMINISTIC SQL SECURITY DEFINER BEGIN DELETE FROM order_items; RETURN 1; END",
            "CREATE FUNCTION peep() RETURNS text READS SQL DATA DETERMINISTIC SQL SECURITY DEFINER RETURN (SELECT max(password_hash) FROM staff_accounts)",
            "CREATE VIEW calls AS SELECT peep() AS x",
        ):  # fmt: skip
            run.execute(statement)
        for user in ("tts_reader", "tts_plain", "tts_writer", "tts_partial", "tts_files", "tts_role"):
            run.execute(f"DROP USER IF EXISTS {user}@'%'")
            run.execute(f"CREATE USER {user}@'%' IDENTIFIED BY 'only-for-tests'")
        for grant in (
            f"SELECT, SHOW VIEW ON {DATABASE}.* TO tts_reader", f"SELECT ON {DATABASE}.* TO tts_plain",
            f"ALL ON {DATABASE}.* TO tts_writer", f"ALL ON {OTHER}.* TO tts_writer",
            f"SELECT (id, city) ON {DATABASE}.customers TO tts_partial", f"SELECT ON {DATABASE}.orders TO tts_partial",
            f"SELECT ON {DATABASE}.* TO tts_files", "FILE ON *.* TO tts_files",
        ):  # fmt: skip
            run.execute(f"GRANT {grant}@'%'")
        run.execute("DROP ROLE IF EXISTS tts_file_role")  # the same right, but through a role
        run.execute("CREATE ROLE tts_file_role")
        run.execute("GRANT FILE ON *.* TO tts_file_role")
        run.execute(f"GRANT SELECT ON {DATABASE}.* TO tts_role@'%'")
        run.execute("GRANT tts_file_role TO tts_role@'%'")
        run.execute("SET DEFAULT ROLE tts_file_role TO tts_role@'%'")


def fingerprint() -> str:
    """Of all data and all object names, to prove that nothing changed."""
    with admin() as db, db.cursor() as run:
        names = f"('{DATABASE}', '{OTHER}')"
        run.execute(f"SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA IN {names} ORDER BY 1, 2")
        found = run.fetchall()
        run.execute(f"SELECT ROUTINE_NAME FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA IN {names} ORDER BY 1")
        state = str(found) + str(run.fetchall())
        for schema, table, kind in found:
            if kind == "BASE TABLE":
                run.execute(f"CHECKSUM TABLE `{schema}`.`{table}`")
                state += str(run.fetchall())
        run.execute("SHOW DATABASES")
        state += str(run.fetchall())
    return hashlib.sha256(state.encode()).hexdigest()
