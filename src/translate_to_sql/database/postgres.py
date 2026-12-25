"""Connect to PostgreSQL and read the structure of one schema.

The connection address never holds a password: that comes from TRANSLATE_TO_SQL_DB_PASSWORD
or from the usual places of libpq (PGPASSWORD, the password file).
"""

import os
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

from translate_to_sql.language.locale import t

from .schema import Column, DatabaseError, Link, Schema, Table

PASSWORD = "TRANSLATE_TO_SQL_DB_PASSWORD"  # noqa: S105 - the name of a variable
LOCAL = {"localhost", "127.0.0.1", "::1", ""}
CONNECT_SECONDS = 5

# Roles that could reach files or programs of the server through a function.
DANGEROUS = "SELECT rolsuper OR EXISTS (SELECT 1 FROM pg_roles g WHERE g.rolname = ANY (%s) AND pg_has_role(r.oid, g.oid, 'MEMBER')) FROM pg_roles r WHERE r.rolname = current_user"
SERVER_ROLES = ["pg_execute_server_program", "pg_read_server_files", "pg_write_server_files"]

RELATIONS = """
SELECT c.oid, c.relname, c.relkind::text IN ('v', 'm')
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'v', 'm') AND NOT c.relispartition
ORDER BY c.relname"""
COLUMNS = """
SELECT a.attrelid, a.attnum, a.attname,
       CASE WHEN y.typtype = 'e' THEN 'enum' ELSE format_type(a.atttypid, a.atttypmod) END,
       a.attnotnull,
       EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = a.attrelid AND i.indisprimary
               AND a.attnum = ANY (i.indkey)),
       has_column_privilege(a.attrelid, a.attnum, 'SELECT')
FROM pg_attribute a JOIN pg_type y ON y.oid = a.atttypid
WHERE a.attrelid = ANY (%s) AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY a.attrelid, a.attnum"""
KEYS = """
SELECT conrelid, conkey, confrelid, confkey FROM pg_constraint
WHERE contype = 'f' AND conrelid = ANY (%s) AND confrelid = ANY (%s) ORDER BY oid"""
VIEW_READS = """
SELECT DISTINCT r.ev_class, CASE WHEN n.nspname = %s THEN c.relname END, a.attname
FROM pg_depend d JOIN pg_rewrite r ON r.oid = d.objid JOIN pg_class c ON c.oid = d.refobjid
JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = d.refobjsubid AND a.attnum > 0
WHERE d.classid = 'pg_rewrite'::regclass AND d.refclassid = 'pg_class'::regclass
  AND r.ev_class = ANY (%s) AND d.refobjid <> r.ev_class AND c.relkind <> 'S'"""
PARTITIONS = """
WITH RECURSIVE parts(oid) AS (
    SELECT inhrelid FROM pg_inherits WHERE inhparent = ANY (%s)
    UNION SELECT i.inhrelid FROM pg_inherits i JOIN parts p ON i.inhparent = p.oid)
SELECT n.nspname, c.relname FROM parts p JOIN pg_class c ON c.oid = p.oid
JOIN pg_namespace n ON n.oid = c.relnamespace"""


def is_postgres(database: object) -> bool:
    return isinstance(database, str) and database.startswith(("postgresql://", "postgres://"))


@dataclass(frozen=True)
class PostgresAddress:
    url: str  # without a password
    name: str  # of the database
    schema: str  # the one schema that is read
    options: dict

    @classmethod
    def parse(cls, url: str) -> "PostgresAddress":
        parts = urlsplit(url)
        if parts.password:
            raise ValueError("password in address")
        query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
        schema = query.pop("schema", "public")
        if unknown := set(query) - {"sslmode", "sslrootcert"}:
            raise ValueError(f"unknown options: {', '.join(sorted(unknown))}")
        # Over a network the password and the rows travel encrypted, or not at all.
        if (parts.hostname or "") not in LOCAL:
            query.setdefault("sslmode", "require")
        options = {
            "host": parts.hostname, "port": parts.port, "user": unquote(parts.username or "") or None,
            "dbname": unquote(parts.path.lstrip("/")) or None, **query,
        }  # fmt: skip
        options = {k: v for k, v in options.items() if v is not None}
        return cls(url, options.get("dbname", "postgres"), schema, options)


def connect(address: PostgresAddress):
    """A connection inside a read-only transaction. Refuses accounts that are too powerful."""
    try:
        import psycopg
    except ImportError:
        raise DatabaseError("The PostgreSQL driver is missing.", t(
            "درایور PostgreSQL نصب نیست. برنامه را با start دوباره اجرا کنید.",
            "The PostgreSQL driver is not installed. Start the app again with the start script.",
        )) from None  # fmt: skip
    try:
        connection = psycopg.connect(
            **address.options,
            password=os.environ.get(PASSWORD) or None,
            connect_timeout=CONNECT_SECONDS,
            application_name="translate-to-sql",
        )
    except psycopg.Error:
        # The original text may name users and hosts, so it stays here.
        raise DatabaseError("Cannot connect.", t(
            f"به دیتابیس {address.name} وصل نشد. نشانی، نام کاربر و رمز را بررسی کنید.",
            f"Could not connect to {address.name}. Check the address, the user and the password.",
        )) from None  # fmt: skip
    try:
        connection.read_only = True
        if connection.execute(DANGEROUS, (SERVER_ROLES,)).fetchone()[0]:
            raise DatabaseError("The account is too powerful.", t(
                "این کاربر دیتابیس superuser است یا به فایل‌های سرور دسترسی دارد. یک کاربر فقط‌خواندنی بسازید.",
                "This database user is a superuser or can reach server files. Create a read-only user.",
            ))  # fmt: skip
    except BaseException:
        connection.close()
        raise
    return connection


@dataclass(frozen=True)
class PostgresStructure:
    schema: Schema
    relations: frozenset[str]  # every relation of the schema, readable or not
    partitions: dict[str, frozenset[tuple[str, str]]]  # table: (schema, name) of its parts
    every_column: dict[str, frozenset[str]]  # including those the account may not read
    views: dict[str, frozenset[tuple[str | None, str | None]]]  # what each view reads


def read_postgres(address: PostgresAddress) -> PostgresStructure:
    connection = connect(address)
    try:
        found = connection.execute(RELATIONS, (address.schema,)).fetchall()
        names = {oid: name for oid, name, _ in found}
        oids = list(names)
        columns: dict[int, dict[int, tuple[Column, bool]]] = {oid: {} for oid in oids}
        for oid, number, name, kind, required, key, readable in connection.execute(COLUMNS, (oids,)):
            columns[oid][number] = (Column(name, kind, not required, key), readable)
        links: dict[int, list[Link]] = {}
        for oid, own, parent, theirs in connection.execute(KEYS, (oids, oids)):
            links.setdefault(oid, []).append(
                Link(
                    tuple(columns[oid][n][0].name for n in own),
                    names[parent],
                    tuple(columns[parent][n][0].name for n in theirs),
                )
            )
        views: dict[str, set] = {name: set() for _, name, is_view in found if is_view}
        for oid, table, column in connection.execute(VIEW_READS, (address.schema, oids)):
            if names[oid] in views:
                views[names[oid]].add((table, column))
        partitions = {
            name: frozenset(connection.execute(PARTITIONS, ([oid],)).fetchall())
            for oid, name in names.items()
        }
    finally:
        connection.close()
    tables = []
    for oid, name, is_view in found:
        readable = tuple(c for c, allowed in columns[oid].values() if allowed)
        if readable:
            kept = {c.name for c in readable}
            keys = tuple(k for k in links.get(oid, ()) if set(k.columns) <= kept)
            tables.append(Table(name, "view" if is_view else "table", readable, keys))
    if not tables:
        raise DatabaseError("Nothing to read.", t(
            f"در schema «{address.schema}» جدولی نیست که این کاربر اجازهٔ خواندنش را داشته باشد.",
            f"The schema {address.schema} has no table that this user may read.",
        ))  # fmt: skip
    every = {names[oid]: frozenset(c.name for c, _ in columns[oid].values()) for oid in oids}
    reads = {name: frozenset(pairs) for name, pairs in views.items()}
    return PostgresStructure(
        Schema(tuple(tables)), frozenset(names.values()), partitions, every, reads
    )
