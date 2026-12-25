"""The only path by which queries reach a PostgreSQL database. The layers: see server.py."""

import json
import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import sqlglot
from sqlglot import exp
from sqlglot.tokens import TokenType

from translate_to_sql.database.postgres import PostgresAddress, connect
from translate_to_sql.database.schema import DatabaseError
from translate_to_sql.database.server import ServerStructure

from .errors import QueryFailed, QueryRejected, Reason
from .gate import CheckedQuery, QueryResult
from .policy import AccessPolicy, Limits
from .server import FUNCTIONS, SYNTAX, ServerGate, no_access
from .validator import ascii_lower

logger = logging.getLogger("translate_to_sql.security")

TYPES = frozenset(
    exp.DataType.Type[name]
    for name in "SMALLINT INT BIGINT DECIMAL FLOAT DOUBLE TEXT VARCHAR CHAR BOOLEAN DATE TIME TIMESTAMP TIMESTAMPTZ INTERVAL".split()
)
UNSAFE_NODES = {
    "ModifyTable", "LockRows", "Function Scan", "Table Function Scan", "Foreign Scan", "Custom Scan",
}  # fmt: skip
SESSION = """
SET LOCAL search_path = '';
SET LOCAL standard_conforming_strings = on;
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = {milliseconds}"""


class PostgresGate(ServerGate):
    """Runs read-only queries on one PostgreSQL schema. Safe to share between threads."""

    dialect = "postgres"
    known = SYNTAX | FUNCTIONS | {exp.Parameter, exp.TimestampTrunc, exp.DateTrunc}
    types = TYPES
    marker = exp.Parameter
    reserved = ("pg_",)

    def __init__(
        self,
        address: PostgresAddress,
        structure: ServerStructure,
        policy: AccessPolicy,
        limits: Limits | None = None,
    ):
        super().__init__(address, structure, policy, limits)
        # What EXPLAIN may name: the allowed tables and the parts they are split into.
        self.readable = {(address.schema, name) for name in self.policy.columns}
        for name in self.policy.columns:
            self.readable |= structure.partitions.get(name, frozenset())

    def check(self, sql: str, params: tuple | list = ()) -> CheckedQuery:
        """Raise unless the query is allowed and compiles. Does not run it."""
        with self._guarded(sql, params) as (_, _, reads):
            return CheckedQuery(reads)

    def run(self, sql: str, params: tuple | list = ()) -> QueryResult:
        """Check everything again, then run. A preview is never proof that a query is safe."""
        import psycopg

        started = time.monotonic()
        with self._guarded(sql, params) as (connection, safe_sql, _):
            # A cursor on the server: rows beyond the limit are never sent.
            with psycopg.RawServerCursor(connection, "answer") as cursor:
                cursor.execute(safe_sql, tuple(params))
                columns = tuple(d.name for d in cursor.description)
                if len(columns) > self.limits.result_columns:
                    raise QueryFailed(
                        f"The result has more than {self.limits.result_columns} columns."
                    )
                rows, truncated, shortened = self._fetch(cursor)
        return QueryResult(columns, tuple(rows), truncated, shortened, time.monotonic() - started)

    @contextmanager
    def _guarded(self, sql: str, params: tuple | list) -> Iterator[tuple]:
        """Validate, open a locked-down transaction, let EXPLAIN confirm. Logs no query text."""
        import psycopg

        event = uuid.uuid4().hex[:12]
        try:
            safe_sql, reads = self._rewrite(sql, params)
            connection = connect(self.address)
            try:
                connection.execute(SESSION.format(milliseconds=int(self.limits.seconds * 1000)))
                self._confirm(connection, safe_sql, params)
                yield connection, safe_sql, reads
            finally:
                connection.close()  # without a commit, so nothing could stay even if it were written
        except QueryRejected as error:
            logger.warning("query %s rejected: %s", event, error.reason)
            raise
        except psycopg.errors.QueryCanceled:
            logger.info("query %s failed: timeout", event)
            text = f"The query was stopped after {self.limits.seconds:g} seconds."
            raise QueryFailed(text, timed_out=True) from None
        except (psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction):
            logger.warning("query %s rejected: by the server", event)
            raise QueryRejected(Reason.FORBIDDEN_ACTION, "PostgreSQL refused this query.") from None
        except psycopg.Error as error:
            logger.info("query %s failed: %s", event, type(error).__name__)
            detail = error.diag.message_primary or "connection lost"
            raise QueryFailed(f"The database could not run the query: {detail}") from None
        except DatabaseError as error:
            logger.info("query %s failed: no connection", event)
            raise QueryFailed(str(error)) from None
        logger.info("query %s ok", event)

    def _confirm(self, connection, sql: str, params: tuple | list) -> None:
        """Compare what PostgreSQL says it will do with what is allowed."""
        import psycopg

        cursor = psycopg.RawCursor(connection)
        cursor.execute(f"EXPLAIN (FORMAT JSON, VERBOSE) {sql}", tuple(params))
        plan = cursor.fetchone()[0]
        stack = [plan if not isinstance(plan, str) else json.loads(plan)]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack += node
            elif isinstance(node, dict):
                stack += [v for v in node.values() if isinstance(v, list | dict)]
                if node.get("Node Type") in UNSAFE_NODES or "Function Name" in node:
                    raise QueryRejected(Reason.FORBIDDEN_ACTION, "This operation is not allowed.")
                name = node.get("Relation Name")
                if name and (node.get("Schema"), name) not in self.readable:
                    raise no_access(name)

    def _number(self, sql: str) -> tuple[str, int]:
        return number_placeholders(sql)

    def _table_name(self, identifier: exp.Identifier) -> str:
        """Unquoted names become lower case."""
        return identifier.name if identifier.args.get("quoted") else ascii_lower(identifier.name)


def number_placeholders(sql: str) -> tuple[str, int]:
    """Write ? as $1, $2, ... in reading order, because the tree may be printed in another one."""
    parts, position, count = [], 0, 0
    for token in sqlglot.tokenize(sql, read="postgres"):
        if token.token_type is TokenType.PLACEHOLDER:
            count += 1
            parts += [sql[position : token.start], f"${count}"]
            position = token.end + 1
    return "".join([*parts, sql[position:]]), count
