"""A PostgreSQL copy of the sample shop, for tests.

Set TEST_POSTGRES_URL to a server that may be changed freely, with a superuser and no password
in the address (use PGPASSWORD), such as postgresql://tester@127.0.0.1:5599/postgres
"""

import functools
import hashlib
import os
import sqlite3
import tempfile
from pathlib import Path

from sample.build import build

ADMIN = os.environ.get("TEST_POSTGRES_URL")
DATABASE = "translate_to_sql_test"
TYPES = {"INTEGER": "integer", "TEXT": "text"}
# Real PostgreSQL types where SQLite only has text and numbers.
BETTER = {("customers", "registered_on"): "date", ("orders", "order_date"): "date",
          ("orders", "total_amount"): "bigint", ("orders", "status"): "order_status",
          ("products", "price"): "numeric(12,2)", ("products", "discontinued"): "boolean"}  # fmt: skip


def address(user: str, extra: str = "") -> str:
    host = ADMIN.split("@")[1].split("/")[0]
    return f"postgresql://{user}@{host}/{DATABASE}{extra}"


def admin():
    import psycopg

    return psycopg.connect(ADMIN.rsplit("/", 1)[0] + "/" + DATABASE, autocommit=True)


@functools.cache  # the tests prove that they change nothing, so once is enough
def create() -> None:
    import psycopg

    with psycopg.connect(ADMIN, autocommit=True) as server:
        server.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
        server.execute(f"CREATE DATABASE {DATABASE}")
        for role in ("tts_reader", "tts_writer", "tts_partial", "tts_files"):
            server.execute(f"DROP ROLE IF EXISTS {role}")
            server.execute(f"CREATE ROLE {role} LOGIN PASSWORD 'only-for-tests'")
        server.execute("GRANT pg_read_server_files TO tts_files")
    with admin() as db, tempfile.TemporaryDirectory() as folder:
        source = sqlite3.connect(build(Path(folder) / "shop.db"))
        db.execute("CREATE TYPE order_status AS ENUM ('pending','shipped','delivered','cancelled','returned')")
        for (table,) in source.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid").fetchall():
            info = source.execute(f"PRAGMA table_info({table})").fetchall()
            links = source.execute(f"PRAGMA foreign_key_list({table})").fetchall()
            keys = ", ".join(c[1] for c in sorted(info, key=lambda c: c[5]) if c[5])
            parts = [f"{c[1]} {BETTER.get((table, c[1]), TYPES[c[2]])}{' NOT NULL' if c[3] else ''}" for c in info]
            parts += [f"PRIMARY KEY ({keys})"] + [f"FOREIGN KEY ({k[3]}) REFERENCES {k[2]} ({k[4]})" for k in links]
            db.execute(f"CREATE TABLE {table} ({', '.join(parts)})")
            with db.cursor().copy(f"COPY {table} FROM STDIN") as copy:
                for row in source.execute(f"SELECT * FROM {table}"):
                    copy.write_row([bool(v) if (table, c[1]) == ("products", "discontinued") else v
                                    for v, c in zip(row, info, strict=True)])  # fmt: skip
        source.close()
        db.execute("""
            CREATE VIEW peek AS SELECT password_hash AS id FROM staff_accounts;
            CREATE VIEW contacts AS SELECT id, phone AS number FROM customers;
            CREATE VIEW contacts_again AS SELECT number AS n FROM contacts;
            CREATE VIEW found AS SELECT id FROM customers WHERE phone LIKE '%1';
            CREATE VIEW whole AS SELECT c AS person FROM customers c;
            CREATE MATERIALIZED VIEW stored AS SELECT phone AS p FROM customers;
            CREATE VIEW cities AS SELECT DISTINCT city FROM customers;
            CREATE TABLE visits (id int, at timestamptz) PARTITION BY RANGE (id);
            CREATE TABLE visits_low PARTITION OF visits FOR VALUES FROM (0) TO (100);
            INSERT INTO visits VALUES (1, '2025-03-31 18:30+00'), (2, '2025-04-01 09:00+00');
            CREATE SCHEMA other; CREATE TABLE other.secrets (x text); INSERT INTO other.secrets VALUES ('s');
            CREATE SEQUENCE counter;
            CREATE FUNCTION wipe() RETURNS int LANGUAGE plpgsql SECURITY DEFINER AS
                $$ BEGIN DELETE FROM public.order_items; RETURN 1; END $$;
            CREATE TABLE "Odd Name" ("Group" text, "a""b" int); INSERT INTO "Odd Name" VALUES ('g', 1);
            GRANT USAGE ON SCHEMA public, other TO tts_reader, tts_writer, tts_partial, tts_files;
            GRANT SELECT ON ALL TABLES IN SCHEMA public, other TO tts_reader, tts_files;
            GRANT ALL ON SCHEMA public TO tts_writer;
            GRANT ALL ON ALL TABLES IN SCHEMA public, other TO tts_writer;
            GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO tts_writer;
            GRANT SELECT (id, city) ON customers TO tts_partial; GRANT SELECT ON orders TO tts_partial""")


def fingerprint() -> str:
    """Of all data and all object names, to prove that nothing changed."""
    with admin() as db:
        state = db.execute("SELECT string_agg(relname || relkind::text || relnamespace::text, ',' ORDER BY oid) FROM pg_class WHERE oid > 16383 AND relkind <> 'i' AND relnamespace::regnamespace::text NOT LIKE 'pg_%'").fetchone()[0]
        for (name,) in db.execute("SELECT quote_ident(schemaname) || '.' || quote_ident(tablename) FROM pg_tables WHERE schemaname IN ('public', 'other') ORDER BY 1").fetchall():
            state += str(db.execute(f"SELECT count(*), md5(string_agg(t::text, '|' ORDER BY t::text)) FROM {name} t").fetchone())
        state += str(db.execute("SELECT last_value, is_called FROM counter").fetchone())
    return hashlib.sha256(state.encode()).hexdigest()
