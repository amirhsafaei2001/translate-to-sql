"""The only path by which queries reach a MySQL database. The layers: see server.py.

Two things differ from PostgreSQL. Values travel inside the text, escaped for the sql_mode and
the character set that connect() fixes for the session. And EXPLAIN is a weaker witness here: it
does not name a table that MySQL has already reduced to a constant.
"""

import logging
import re
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

from translate_to_sql.database.mysql import (
    MySQLAddress,
    MySQLStructure,
    calls_stored_function,
    connect,
)
from translate_to_sql.database.schema import DatabaseError

from .errors import QueryFailed, QueryRejected, Reason
from .gate import CheckedQuery, QueryResult
from .policy import AccessPolicy, Limits
from .server import FUNCTIONS, SYNTAX, ServerGate, no_access

logger = logging.getLogger("translate_to_sql.security")

E = exp
TYPES = frozenset(
    exp.DataType.Type[name]
    for name in "BIGINT UBIGINT INT DECIMAL FLOAT DOUBLE VARCHAR CHAR TEXT DATE DATETIME TIMESTAMP TIME".split()
)
MORE = {
    E.Placeholder, E.IntDiv, E.TsOrDsToDate, E.TsOrDsToTimestamp, E.Date, E.Year, E.Quarter, E.Month,
    E.Day, E.DateDiff, E.DateAdd, E.DateSub, E.Left, E.Right, E.Trunc,
}  # fmt: skip
SYSTEM = {"mysql", "information_schema", "performance_schema", "sys"}
# Should one of these ever pass the parser, the server's own text still names it.
SIDE_EFFECTS = {"sleep", "benchmark", "load_file", "get_lock", "release_lock", "release_all_locks"}
SPECIAL = re.compile(r"[\\'\"\x00-\x1f]")

TIMEOUTS = {1205, 3024}  # waiting for a lock, running
LOST = {2006, 2013}
REFUSED = {1044, 1142, 1143, 1227, 1290, 1345, 1370, 1792}  # no right to it, or READ ONLY


class MySQLGate(ServerGate):
    """Runs read-only queries on one MySQL database. Safe to share between threads."""

    dialect = "mysql"
    known = SYNTAX | FUNCTIONS | MORE
    named = frozenset({"now"})
    types = TYPES
    marker = exp.Placeholder
    prefix = "p"
    reserved = ()

    def __init__(
        self,
        address: MySQLAddress,
        structure: MySQLStructure,
        policy: AccessPolicy,
        limits: Limits | None = None,
    ):
        super().__init__(address, structure, policy, limits)
        self.ignores_case = structure.ignores_case
        self.real_names = {self._case(name): name for name in self.relations}
        self.databases = {d.lower() for d in structure.databases} | SYSTEM

    def check(self, sql: str, params: tuple | list = ()) -> CheckedQuery:
        """Raise unless the query is allowed and compiles. Does not run it."""
        with self._guarded(sql, params) as (_, _, reads):
            return CheckedQuery(reads)

    def run(self, sql: str, params: tuple | list = ()) -> QueryResult:
        """Check everything again, then run. A preview is never proof that a query is safe."""
        from pymysql.cursors import SSCursor

        started = time.monotonic()
        with self._guarded(sql, params) as (connection, safe_sql, _):
            cursor = connection.cursor(SSCursor)  # rows arrive one by one, not all at once
            cursor.execute(safe_sql)
            columns = tuple(d[0] for d in cursor.description)
            if len(columns) > self.limits.result_columns:
                _abandon(connection, cursor)
                raise QueryFailed(f"The result has more than {self.limits.result_columns} columns.")
            rows, truncated, shortened = self._fetch(cursor)
            if truncated:
                _abandon(connection, cursor)
        return QueryResult(columns, tuple(rows), truncated, shortened, time.monotonic() - started)

    @contextmanager
    def _guarded(self, sql: str, params: tuple | list) -> Iterator[tuple]:
        """Validate, open a locked-down transaction, let EXPLAIN confirm. Logs no query text."""
        import pymysql

        event, started = uuid.uuid4().hex[:12], time.monotonic()
        try:
            safe_sql, reads = self._rewrite(sql, params)
            connection = connect(self.address, self.limits.seconds)
            try:
                self._confirm(connection, safe_sql)
                yield connection, safe_sql, reads
            finally:
                if connection.open:
                    connection.close()  # without a commit
        except QueryRejected as error:
            logger.warning("query %s rejected: %s", event, error.reason)
            raise
        except pymysql.Error as error:
            code = error.args[0] if error.args else 0
            late = time.monotonic() - started > self.limits.seconds
            if code in TIMEOUTS or (code in LOST and late):
                logger.info("query %s failed: timeout", event)
                text = f"The query was stopped after {self.limits.seconds:g} seconds."
                raise QueryFailed(text, timed_out=True) from None
            if code in REFUSED:
                logger.warning("query %s rejected: by the server", event)
                raise QueryRejected(Reason.FORBIDDEN_ACTION, "MySQL refused this query.") from None
            logger.info("query %s failed: %s", event, code)
            detail = error.args[1] if len(error.args) > 1 and code not in LOST else "connection lost"
            raise QueryFailed(f"The database could not run the query: {detail}") from None
        except DatabaseError as error:
            logger.info("query %s failed: no connection", event)
            raise QueryFailed(str(error)) from None
        logger.info("query %s ok", event)

    def _confirm(self, connection, sql: str) -> None:
        """Compare what MySQL says it will do with what is allowed."""
        with connection.cursor() as cursor:
            cursor.execute(f"EXPLAIN FORMAT=TRADITIONAL {sql}")
            steps = cursor.fetchall()
            cursor.execute("SHOW WARNINGS")
            notes = [text for _, code, text in cursor.fetchall() if code == 1003]
        if len(notes) != 1:
            raise QueryRejected(Reason.FORBIDDEN_ACTION, "MySQL did not confirm this query.")
        try:
            aliases = {a.name for a in sqlglot.parse_one(sql, read="mysql").find_all(exp.TableAlias)}
            tokens = sqlglot.tokenize(notes[0], read="mysql")
            if calls_stored_function(tokens):
                raise QueryRejected(Reason.FORBIDDEN_FUNCTION, "Stored functions are not allowed.")
        except (SqlglotError, RecursionError):
            raise QueryRejected(Reason.FORBIDDEN_ACTION, "MySQL did not confirm this query.") from None
        for step in steps:
            name = self.real_names.get(self._case(step[2] or ""))
            if name and name not in self.policy.columns and step[2] not in aliases:
                raise no_access(name)
        # The note is the query with every view opened and every name written in full.
        position = 0
        while position < len(tokens):
            parts = [tokens[position]]
            position += 1
            while position + 1 < len(tokens) and tokens[position].token_type is TokenType.DOT:
                parts.append(tokens[position + 1])
                position += 2
            called = position < len(tokens) and tokens[position].token_type is TokenType.L_PAREN
            if called and parts[-1].text.lower() in SIDE_EFFECTS:
                raise QueryRejected(Reason.FORBIDDEN_FUNCTION, "This function is not allowed.")
            # database.table; three parts are a column
            if len(parts) == 2 and parts[0].text.lower() in self.databases:
                name = self.real_names.get(self._case(parts[1].text))
                own = parts[0].text.lower() == self.address.schema.lower()
                if not own or name not in self.policy.columns:
                    raise no_access(parts[1].text)

    # --- how MySQL reads the text

    def _case(self, name: str) -> str:
        return name.lower() if self.ignores_case else name

    def _table_name(self, identifier: exp.Identifier) -> str:
        return self.real_names.get(self._case(identifier.name), self._case(identifier.name))

    def _is_own_schema(self, identifier: exp.Identifier) -> bool:
        return self._case(identifier.name) == self._case(self.address.schema)

    def _number(self, sql: str) -> tuple[str, int]:
        parts, position, count, gaps = [], 0, 0, []
        for token in sqlglot.tokenize(sql, read="mysql"):
            gaps.append(sql[position : token.start])
            if token.token_type is TokenType.PLACEHOLDER:
                count += 1
                parts += [sql[position : token.start], f":p{count}"]
            else:
                parts.append(sql[position : token.end + 1])
            position = token.end + 1
        gaps.append(sql[position:])
        # MySQL runs the inside of /*! ... */, which the parser takes for a comment.
        if any(re.search(r"/\*M?!", gap) for gap in gaps):
            raise QueryRejected(Reason.FORBIDDEN_ACTION, "Executable comments are not allowed.")
        return "".join([*parts, sql[position:]]), count

    def _bind(self, tree: exp.Expression, params: tuple | list) -> None:
        for literal in list(tree.find_all(exp.Literal)):
            if literal.is_string and SPECIAL.search(literal.this):
                if isinstance(literal.parent, exp.TimeToStr):
                    raise QueryRejected(Reason.FORBIDDEN_ACTION, "This date format is not allowed.")
                literal.replace(exp.Var(this=_written(literal.this)))
        for marker in list(tree.find_all(exp.Placeholder)):
            marker.replace(exp.Var(this=_written(params[int(marker.name[1:]) - 1])))

    def _reads(self, tree: exp.Expression) -> dict[str, tuple[str, ...]]:
        """MySQL ignores case in the names of columns, so write them as the tables do."""
        real = {c.lower(): c for columns in self.all_columns.values() for c in columns}
        copy = tree.copy()
        for column in copy.find_all(exp.Column):
            if isinstance(column.this, exp.Identifier):
                column.this.set("this", real.get(column.name.lower(), column.name))
        for table in copy.find_all(exp.Table):
            if not table.args.get("is_cte"):
                table.this.set("this", self._table_name(table.this))
        return super()._reads(copy)


def _written(value) -> str:
    """A value as SQL text.

    Not as hexadecimal: MySQL prints such a string without escapes in the note that _confirm
    reads, so a value could disturb it.
    """
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, int | float):
        return f"({value!r})" if value < 0 else repr(value)
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


def _abandon(connection, cursor) -> None:
    """Hang up in the middle of a result; the driver would read all of the rest first."""
    if cursor._result is not None:
        cursor._result.unbuffered_active = False
        cursor._result = None
    connection._force_close()
