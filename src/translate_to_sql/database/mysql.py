"""Connect to MySQL and read the structure of one database."""

import os
import re
import ssl
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

from translate_to_sql.language.locale import t

from .schema import Column, DatabaseError, Link, Schema, Table
from .server import (
    CONNECT_SECONDS,
    LOCAL,
    PASSWORD,
    ServerStructure,
    cannot_connect,
    driver_missing,
    nothing_to_read,
    too_powerful,
)

# Rights over the whole server that no reader needs. FILE reads and writes files of the server.
DANGEROUS = {
    "ALL PRIVILEGES", "FILE", "SUPER", "SHUTDOWN", "CREATE USER", "SYSTEM_USER", "SYSTEM_VARIABLES_ADMIN",
}  # fmt: skip
GLOBAL_GRANT = re.compile(r"GRANT (.+) ON \*\.\* TO ")
SSL_MODES = ("REQUIRED", "VERIFY_CA", "VERIFY_IDENTITY")
SESSION = """
SET SESSION sql_mode = 'ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES', lock_wait_timeout = 2,
    div_precision_increment = 10, group_concat_max_len = 1000000"""

COLUMNS = """
SELECT c.TABLE_NAME, t.TABLE_TYPE, c.COLUMN_NAME,
       IF(c.DATA_TYPE = 'enum', 'enum', c.COLUMN_TYPE), c.IS_NULLABLE = 'YES', c.COLUMN_KEY = 'PRI',
       FIND_IN_SET('select', c.PRIVILEGES) > 0
FROM information_schema.COLUMNS c JOIN information_schema.TABLES t
  ON t.TABLE_SCHEMA = c.TABLE_SCHEMA AND t.TABLE_NAME = c.TABLE_NAME
WHERE c.TABLE_SCHEMA = %s ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION"""
KEYS = """
SELECT TABLE_NAME, CONSTRAINT_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
FROM information_schema.KEY_COLUMN_USAGE
WHERE TABLE_SCHEMA = %s AND REFERENCED_TABLE_SCHEMA = TABLE_SCHEMA
ORDER BY TABLE_NAME, CONSTRAINT_NAME, ORDINAL_POSITION"""
PARTLY_GRANTED = """
SELECT DISTINCT TABLE_NAME FROM information_schema.COLUMN_PRIVILEGES WHERE TABLE_SCHEMA = %s"""
VIEWS = "SELECT TABLE_NAME, VIEW_DEFINITION FROM information_schema.VIEWS WHERE TABLE_SCHEMA = %s"


@dataclass(frozen=True)
class MySQLAddress:
    url: str  # without a password
    name: str  # of the database
    options: dict
    ssl_mode: str | None  # None: encrypted if the server can, only for this computer
    ssl_ca: str | None

    dialect = "mysql"

    @property
    def schema(self) -> str:
        return self.name

    @classmethod
    def parse(cls, url: str) -> "MySQLAddress":
        parts = urlsplit(url)
        if parts.password is not None:
            raise ValueError("password in address")
        query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
        mode, ca = query.pop("ssl-mode", None), query.pop("ssl-ca", None)
        if query:
            raise ValueError(f"unknown options: {', '.join(sorted(query))}")
        name = unquote(parts.path.lstrip("/"))
        if not name or not parts.username:
            raise ValueError("the address needs a user and a database")
        if mode is not None and mode.upper() not in SSL_MODES:
            raise ValueError(f"ssl-mode must be one of {', '.join(SSL_MODES)}")
        # Over a network the password and the rows travel encrypted, or not at all.
        if mode is None and (parts.hostname or "") not in LOCAL:
            mode = "REQUIRED"
        options = {"host": parts.hostname or "localhost", "port": parts.port or 3306,
                   "user": unquote(parts.username), "database": name}  # fmt: skip
        return cls(url, name, options, mode and mode.upper(), ca)

    def encryption(self) -> ssl.SSLContext | None:
        if self.ssl_mode is None:
            return None
        context = ssl.create_default_context(cafile=self.ssl_ca)
        # The certificates MySQL makes for itself miss fields that the strict check wants.
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        context.check_hostname = self.ssl_mode == "VERIFY_IDENTITY"
        if self.ssl_mode == "REQUIRED":
            context.verify_mode = ssl.CERT_NONE
        return context


def connect(address: MySQLAddress, seconds: float = 30):
    """A connection inside a read-only transaction. Refuses accounts that are too powerful."""
    try:
        import pymysql
    except ImportError:
        raise driver_missing("MySQL") from None
    try:
        encryption = address.encryption()
        connection = pymysql.connect(
            **address.options,
            password=os.environ.get(PASSWORD, ""),
            charset="utf8mb4",
            ssl=encryption,
            connect_timeout=CONNECT_SECONDS,
            read_timeout=seconds + 5,  # if the server's own time limit does not work
            local_infile=False,
            program_name="translate-to-sql",
        )
    except (pymysql.Error, OSError, RuntimeError):
        raise cannot_connect(address.name) from None
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT version()")
            version = cursor.fetchone()[0]
            if "mariadb" in version.lower() or int(version.split(".")[0]) < 8:
                raise DatabaseError("Unsupported server.", t(
                    "این سرور پشتیبانی نمی‌شود. MySQL 8.0 یا بالاتر لازم است؛ MariaDB هنوز آزموده نشده است.",
                    "This server is not supported. MySQL 8.0 or newer is needed; MariaDB is not tested yet.",
                ))  # fmt: skip
            cursor.execute("SHOW GRANTS")  # including those of active roles
            for (grant,) in cursor.fetchall():
                found = GLOBAL_GRANT.match(grant)
                if found and DANGEROUS & set(found[1].split(", ")):
                    raise too_powerful()
            cursor.execute(SESSION)
            cursor.execute("SET SESSION max_execution_time = %s", (int(seconds * 1000),))
            cursor.execute("SET SESSION TRANSACTION READ ONLY")
            cursor.execute("START TRANSACTION READ ONLY")
    except pymysql.Error:
        connection.close()
        raise cannot_connect(address.name) from None
    except BaseException:
        connection.close()
        raise
    return connection


@dataclass(frozen=True)
class MySQLStructure(ServerStructure):
    ignores_case: bool = False  # in table names; depends on the system the server runs on
    databases: frozenset[str] = frozenset()


def read_mysql(address: MySQLAddress) -> MySQLStructure:
    import pymysql

    connection = connect(address)
    try:
        with connection.cursor() as cursor:

            def rows(sql: str, *values) -> tuple:
                cursor.execute(sql, values or None)
                return cursor.fetchall()

            ignores_case = rows("SELECT @@lower_case_table_names")[0][0] != 0
            databases = {name for (name,) in rows("SHOW DATABASES")}
            columns = rows(COLUMNS, address.name)
            keys = rows(KEYS, address.name)
            partly = {name for (name,) in rows(PARTLY_GRANTED, address.name)}
            definitions = dict(rows(VIEWS, address.name))
    except pymysql.Error:
        raise cannot_connect(address.name) from None
    finally:
        connection.close()

    kinds: dict[str, str] = {}
    readable: dict[str, list[Column]] = {}
    every: dict[str, set[str]] = {}
    for table, kind, name, type_, nullable, primary, may_read in columns:
        kinds[table] = "view" if kind == "VIEW" else "table"
        every.setdefault(table, set()).add(name)
        if may_read:
            readable.setdefault(table, []).append(Column(name, type_, bool(nullable), bool(primary)))
    for table in partly & set(every):
        # MySQL does not tell this account about its closed columns, only that there may be some.
        every[table].add("")
    raw: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    for table, key, own, parent, theirs in keys:
        raw.setdefault((table, key), []).append((own, parent, theirs))
    tables = []
    for name, found in readable.items():
        kept = {c.name for c in found}
        links = tuple(
            Link(tuple(p[0] for p in parts), parts[0][1], tuple(p[2] for p in parts))
            for (table, _), parts in raw.items()
            if table == name and parts[0][1] in every and {p[0] for p in parts} <= kept
        )
        tables.append(Table(name, kinds[name], tuple(found), links))
    if not tables:
        raise nothing_to_read(address.name)
    columns_of = {name: frozenset(names) for name, names in every.items()}
    views = {
        name: _view_reads(definitions.get(name), address.name, columns_of, ignores_case)
        for name, kind in kinds.items()
        if kind == "view"
    }
    return MySQLStructure(
        Schema(tuple(tables)), frozenset(every), columns_of, views,
        ignores_case=ignores_case, databases=frozenset(databases | {address.name}),
    )  # fmt: skip


def calls_stored_function(tokens: list) -> bool:
    """In text written by MySQL itself, which quotes the names of stored functions only."""
    return any(
        a.token_type is TokenType.IDENTIFIER and b.token_type is TokenType.L_PAREN
        for a, b in zip(tokens, tokens[1:], strict=False)
    )


def _view_reads(
    definition: str | None, database: str, columns: dict[str, frozenset[str]], ignores_case: bool
) -> frozenset[tuple[str | None, str | None]] | None:
    """Tables and columns behind a view. MySQL shows the definition only with SHOW VIEW rights.

    A column counts for each table of the view that has one of that name, so doubt closes a view.
    """
    if not definition:
        return None
    try:
        if calls_stored_function(sqlglot.tokenize(definition, read="mysql")):
            return None  # it may read anything with the rights of its owner
        tree = sqlglot.parse_one(definition, read="mysql")
    except (SqlglotError, RecursionError):
        return None
    # MySQL writes every * out, and count(*) as count(0), so a star here is not understood.
    if tree.find(exp.Dot, exp.Command, exp.Star):
        return None
    known = {(n.lower() if ignores_case else n): n for n in columns}
    ctes = {c.alias for c in tree.find_all(exp.CTE)}
    used = {c.name.lower() for c in tree.find_all(exp.Column)}
    reads: set[tuple[str | None, str | None]] = set()
    for table in tree.find_all(exp.Table):
        if not table.db and table.name in ctes:
            continue
        name = known.get(table.name.lower() if ignores_case else table.name)
        if table.db.lower() != database.lower() or name is None:
            reads.add((None, None))
            continue
        found = {(name, c) for c in columns[name] if c.lower() in used}
        reads |= found or {(name, None)}
    return frozenset(reads)
