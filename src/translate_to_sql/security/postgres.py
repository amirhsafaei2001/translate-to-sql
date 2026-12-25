"""The only path by which queries reach a PostgreSQL database.

PostgreSQL has no authorizer like SQLite, so the layers differ:
1. the text must parse as one SELECT made only of known-safe kinds of syntax;
2. the text that runs is written anew from that tree. Tables become schema-qualified, and a
   table with hidden columns becomes a subquery that does not contain them;
3. PostgreSQL's own EXPLAIN must name no other table and no function that produces rows;
4. everything happens in a READ ONLY transaction with time limits, under an account that may
   not be a superuser.
"""

import datetime
import json
import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope
from sqlglot.tokens import TokenType

from translate_to_sql.database.postgres import PostgresAddress, PostgresStructure, connect
from translate_to_sql.database.schema import DatabaseError

from .errors import QueryFailed, QueryRejected, Reason
from .gate import CheckedQuery, QueryResult
from .policy import AccessPolicy, Limits, without_closed_views
from .validator import FORBIDDEN_NODES, ascii_lower, check_text, check_values, has_bound_key

logger = logging.getLogger("translate_to_sql.security")

E = exp
# Default deny: any other kind of syntax is refused, including kinds sqlglot adds later.
SYNTAX = frozenset({
    E.Select, E.Union, E.Intersect, E.Except, E.Subquery, E.With, E.CTE, E.From, E.Join, E.Where,
    E.Group, E.Having, E.Order, E.Ordered, E.Limit, E.Offset, E.Distinct, E.Alias, E.TableAlias,
    E.Table, E.Column, E.Identifier, E.Star, E.Literal, E.Null, E.Boolean, E.Parameter, E.Tuple,
    E.Paren, E.Neg, E.Not, E.And, E.Or, E.EQ, E.NEQ, E.GT, E.GTE, E.LT, E.LTE, E.Is, E.In,
    E.NullSafeEQ, E.NullSafeNEQ, E.Between, E.Like, E.ILike, E.Exists, E.Any, E.All, E.Case, E.If,
    E.Cast, E.DataType, E.DataTypeParam, E.Interval, E.Var, E.Add, E.Sub, E.Mul, E.Div, E.Mod, E.DPipe,
    E.Window, E.WindowSpec, E.Filter,
})  # fmt: skip
FUNCTIONS = frozenset({
    E.Count, E.Sum, E.Avg, E.Min, E.Max, E.GroupConcat, E.RowNumber, E.Rank, E.DenseRank, E.PercentRank,
    E.CumeDist, E.Ntile, E.Lag, E.Lead, E.FirstValue, E.LastValue, E.NthValue, E.Coalesce, E.Nullif,
    E.Abs, E.Ceil, E.Floor, E.Round, E.Sqrt, E.Pow, E.Exp, E.Ln, E.Sign, E.Greatest, E.Least,
    E.Lower, E.Upper, E.Length, E.Trim, E.Substring, E.StrPosition, E.Concat, E.Extract, E.TimeToStr,
    E.TimestampTrunc, E.DateTrunc, E.CurrentDate, E.CurrentTimestamp,
})  # fmt: skip
TYPES = {
    exp.DataType.Type[name]
    for name in "SMALLINT INT BIGINT DECIMAL FLOAT DOUBLE TEXT VARCHAR CHAR BOOLEAN DATE TIME TIMESTAMP TIMESTAMPTZ INTERVAL".split()
}
UNSAFE_NODES = {
    "ModifyTable", "LockRows", "Function Scan", "Table Function Scan", "Foreign Scan", "Custom Scan",
}  # fmt: skip
SESSION = """
SET LOCAL search_path = '';
SET LOCAL standard_conforming_strings = on;
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = {milliseconds}"""


class PostgresGate:
    """Runs read-only queries on one PostgreSQL schema. Safe to share between threads."""

    dialect = "postgres"

    def __init__(
        self,
        address: PostgresAddress,
        structure: PostgresStructure,
        policy: AccessPolicy,
        limits: Limits | None = None,
    ):
        self.address = address
        self.policy = policy = without_closed_views(policy, structure.views, structure.every_column)
        self.limits = limits or Limits()
        self.relations = structure.relations
        self.all_columns = {t.name: tuple(c.name for c in t.columns) for t in structure.schema.tables}
        self.every_column = structure.every_column
        # What EXPLAIN may name: the allowed tables and the parts they are split into.
        self.readable = {(address.schema, name) for name in policy.columns}
        for name in policy.columns:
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

    def _fetch(self, cursor) -> tuple[list[tuple], bool, bool]:
        rows, size, shortened = [], 0, False
        while batch := cursor.fetchmany(min(200, self.limits.rows + 1 - len(rows))):
            for raw in batch:
                if len(rows) >= self.limits.rows or size > self.limits.result_chars:
                    return rows, True, shortened
                row = []
                for value in map(_plain, raw):
                    if isinstance(value, bytes):
                        value, shortened = f"<{len(value)} bytes>", True
                    elif isinstance(value, str) and len(value) > self.limits.cell_chars:
                        value, shortened = value[: self.limits.cell_chars] + "…", True
                    size += len(value) if isinstance(value, str) else 8
                    row.append(value)
                rows.append(tuple(row))
        return rows, False, shortened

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
                    raise _no_access(name)

    # --- layers 1 and 2: the tree

    def _rewrite(self, sql: str, params: tuple | list) -> tuple[str, dict[str, tuple[str, ...]]]:
        check_text(sql, self.limits)
        try:
            numbered, count = _number_placeholders(sql)
            trees = [s for s in sqlglot.parse(numbered, read="postgres") if s is not None]
        except (SqlglotError, RecursionError):
            raise QueryRejected(Reason.SYNTAX, "This is not a valid SQL query.") from None
        if not trees:
            raise QueryRejected(Reason.EMPTY, "The query is empty.")
        if len(trees) > 1:
            raise QueryRejected(Reason.MULTIPLE_STATEMENTS, "Only one statement is allowed.")
        tree = trees[0]
        self._check_syntax(tree)
        numbers = sorted(int(p.name) for p in tree.find_all(exp.Parameter))
        if numbers != list(range(1, count + 1)):
            raise QueryRejected(Reason.PARAMETERS, "Use only ? as a placeholder.")
        if any(has_bound_key(n, exp.Parameter) for n in tree.find_all(exp.Ordered, exp.Group)):
            raise QueryRejected(
                Reason.PARAMETERS, "A placeholder cannot stand for a column to sort or group by."
            )
        check_values(params, count, self.limits)
        self._check_tables(tree)
        reads = self._reads(tree)
        for table in list(tree.find_all(exp.Table)):
            self._qualify(table)
        for node in tree.walk():
            node.comments = None
        return tree.sql(dialect="postgres"), reads

    def _check_syntax(self, tree: exp.Expression) -> None:
        nodes = list(tree.walk())
        if any(isinstance(n, FORBIDDEN_NODES) for n in nodes):
            raise QueryRejected(Reason.NOT_SELECT, "Only SELECT queries are allowed.")
        if isinstance(tree, exp.Alias | exp.Condition) and not isinstance(tree, exp.Subquery):
            raise QueryRejected(Reason.SYNTAX, "This is not a valid SQL query.")
        if not isinstance(tree, exp.Select | exp.SetOperation | exp.Subquery):
            raise QueryRejected(Reason.NOT_SELECT, "Only SELECT queries are allowed.")
        for node in nodes:
            kind = type(node)
            if kind in SYNTAX or kind in FUNCTIONS:
                if kind is exp.DataType and node.this not in TYPES:
                    raise QueryRejected(Reason.FORBIDDEN_ACTION, "This data type is not allowed.")
                continue
            if isinstance(node, exp.Func):
                name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
                raise QueryRejected(
                    Reason.FORBIDDEN_FUNCTION, f"Function {name.lower()} is not allowed."
                )
            raise QueryRejected(Reason.FORBIDDEN_ACTION, f"{kind.__name__} is not allowed.")

    def _check_tables(self, tree: exp.Expression) -> None:
        ctes = {_fold(c.args["alias"].this) for c in tree.find_all(exp.CTE)}
        for name in ctes:
            # A CTE must not wear the name of a real table: out of its scope it would mean that table.
            if name in self.relations or name.startswith("pg_"):
                raise _no_access(name)
        for table in tree.find_all(exp.Table):
            extra = {k for k, v in table.args.items() if v} - {"this", "alias", "db", "joins"}
            if not isinstance(table.this, exp.Identifier) or extra:
                raise QueryRejected(Reason.FORBIDDEN_ACTION, "Only plain tables can be read.")
            name, schema = _fold(table.this), table.args.get("db")
            if schema is None and name in ctes:
                table.set("is_cte", True)
            elif name not in self.policy.columns or (
                schema is not None and _fold(schema) != self.address.schema
            ):
                raise _no_access(name)

    def _qualify(self, table: exp.Table) -> None:
        if table.args.pop("is_cte", False):
            return
        name = _fold(table.this)
        real = exp.table_(exp.to_identifier(name, quoted=True), db=exp.to_identifier(self.address.schema, quoted=True))
        allowed = self.policy.columns[name]
        if allowed == self.every_column[name]:
            table.set("this", real.this)
            table.set("db", real.args["db"])
            return
        visible = [exp.column(exp.to_identifier(c, quoted=True)) for c in self.all_columns[name] if c in allowed]
        alias = table.args.get("alias") or exp.TableAlias(this=exp.to_identifier(name, quoted=True))
        joins = table.args.get("joins")
        table.replace(exp.Subquery(this=exp.select(*visible).from_(real), alias=alias, joins=joins))

    def _reads(self, tree: exp.Expression) -> dict[str, tuple[str, ...]]:
        """Tables and columns the query uses. Also names a hidden column in a clear message."""
        reads: dict[str, list[str]] = {
            _fold(t.this): [] for t in tree.find_all(exp.Table) if not t.args.get("is_cte")
        }
        known = {t: dict.fromkeys(c, "text") for t, c in self.all_columns.items()}
        try:
            copy = tree.copy()
            full = qualify(copy, schema=known, dialect="postgres", validate_qualify_columns=False)
            scopes = traverse_scope(full)
        except (SqlglotError, RecursionError, KeyError, AttributeError):
            return {name: () for name in reads}
        stars = bool(tree.find(exp.Star)) and any(
            not isinstance(s.parent, exp.Count) for s in tree.find_all(exp.Star)
        )
        for scope in scopes:
            for column in scope.columns:
                source = scope.sources.get(column.table)
                table = _fold(source.this) if isinstance(source, exp.Table) else None
                if table not in reads or column.name not in self.all_columns[table]:
                    continue
                if column.name not in self.policy.columns[table]:
                    if stars:
                        continue  # "*" simply leaves the closed columns out
                    raise _no_access(f"{table}.{column.name}")
                if column.name not in reads[table]:
                    reads[table].append(column.name)
        return {name: tuple(columns) for name, columns in reads.items()}


def _no_access(what: str) -> QueryRejected:
    return QueryRejected(Reason.FORBIDDEN_DATA, f"Access to {what} is not allowed.")


def _fold(identifier: exp.Identifier) -> str:
    """The name PostgreSQL will look for: unquoted names become lower case."""
    return identifier.name if identifier.args.get("quoted") else ascii_lower(identifier.name)


def _number_placeholders(sql: str) -> tuple[str, int]:
    """Write ? as $1, $2, ... in reading order, because the tree may be printed in another one."""
    parts, position, count = [], 0, 0
    for token in sqlglot.tokenize(sql, read="postgres"):
        if token.token_type is TokenType.PLACEHOLDER:
            count += 1
            parts += [sql[position : token.start], f"${count}"]
            position = token.end + 1
    return "".join([*parts, sql[position:]]), count


def _plain(value):
    """Values as SQLite would give them: numbers, text and nothing else."""
    if isinstance(value, Decimal):
        return int(value) if value.is_finite() and value == value.to_integral_value() else float(value)
    if isinstance(value, datetime.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, datetime.date | datetime.time):
        return value.isoformat()
    if value is None or isinstance(value, bool | int | float | str | bytes):
        return value
    if isinstance(value, list | dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)
