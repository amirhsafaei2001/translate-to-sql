"""The part of the query gate that PostgreSQL and MySQL share: everything done on the tree.

Neither has an authorizer like SQLite, so their layers differ:
1. the text must parse as one SELECT made only of known-safe kinds of syntax;
2. the text that runs is written anew from that tree. Tables become schema-qualified, and a
   table with hidden columns becomes a subquery that does not contain them;
3. the server's own EXPLAIN must name no other table;
4. everything happens in a READ ONLY transaction with time limits, under an account that may
   not be an administrator.
The modules postgres and mysql add layers 3 and 4.
"""

import datetime
import json
import logging
from decimal import Decimal

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from translate_to_sql.database.server import ServerStructure

from .errors import QueryRejected, Reason
from .policy import AccessPolicy, Limits, without_closed_views
from .validator import FORBIDDEN_NODES, ascii_lower, check_text, check_values, has_bound_key

logger = logging.getLogger("translate_to_sql.security")

E = exp
# Default deny: any other kind of syntax is refused, including kinds sqlglot adds later.
SYNTAX = frozenset({
    E.Select, E.Union, E.Intersect, E.Except, E.Subquery, E.With, E.CTE, E.From, E.Join, E.Where,
    E.Group, E.Having, E.Order, E.Ordered, E.Limit, E.Offset, E.Distinct, E.Alias, E.TableAlias,
    E.Table, E.Column, E.Identifier, E.Star, E.Literal, E.Null, E.Boolean, E.Tuple,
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
    E.CurrentDate, E.CurrentTimestamp,
})  # fmt: skip


class ServerGate:
    """Checks and rewrites queries for one schema of a server."""

    dialect: str
    known: frozenset[type]  # kinds of syntax and functions
    named: frozenset[str] = frozenset()  # functions that the parser knows by name only
    types: frozenset  # data types for CAST
    marker: type  # the kind of node a numbered placeholder becomes
    prefix = ""  # before its number
    reserved: tuple[str, ...]  # how names of system tables start

    def __init__(
        self,
        address,
        structure: ServerStructure,
        policy: AccessPolicy,
        limits: Limits | None = None,
    ):
        self.address = address
        self.policy = without_closed_views(policy, structure.views, structure.every_column)
        self.limits = limits or Limits()
        self.relations = structure.relations
        self.all_columns = {t.name: tuple(c.name for c in t.columns) for t in structure.schema.tables}
        self.every_column = structure.every_column

    def _fetch(self, cursor) -> tuple[list[tuple], bool, bool]:
        rows, size, shortened = [], 0, False
        while batch := cursor.fetchmany(min(200, self.limits.rows + 1 - len(rows))):
            for raw in batch:
                if len(rows) >= self.limits.rows or size > self.limits.result_chars:
                    return rows, True, shortened
                row = []
                for value in map(plain, raw):
                    if isinstance(value, bytes):
                        value, shortened = f"<{len(value)} bytes>", True
                    elif isinstance(value, str) and len(value) > self.limits.cell_chars:
                        value, shortened = value[: self.limits.cell_chars] + "…", True
                    size += len(value) if isinstance(value, str) else 8
                    row.append(value)
                rows.append(tuple(row))
        return rows, False, shortened

    def _number(self, sql: str) -> tuple[str, int]:
        """Number the ? in reading order, because the tree may be printed in another one."""
        raise NotImplementedError

    def _table_name(self, identifier: exp.Identifier) -> str:
        """The name the server will look for."""
        raise NotImplementedError

    def _is_own_schema(self, identifier: exp.Identifier) -> bool:
        return self._table_name(identifier) == self.address.schema

    def _bind(self, tree: exp.Expression, params: tuple | list) -> None:
        """For servers that get the values inside the text."""

    def _rewrite(self, sql: str, params: tuple | list) -> tuple[str, dict[str, tuple[str, ...]]]:
        check_text(sql, self.limits)
        try:
            numbered, count = self._number(sql)
            trees = [s for s in sqlglot.parse(numbered, read=self.dialect) if s is not None]
        except (SqlglotError, RecursionError):
            raise QueryRejected(Reason.SYNTAX, "This is not a valid SQL query.") from None
        if not trees:
            raise QueryRejected(Reason.EMPTY, "The query is empty.")
        if len(trees) > 1:
            raise QueryRejected(Reason.MULTIPLE_STATEMENTS, "Only one statement is allowed.")
        tree = trees[0]
        self._check_syntax(tree)
        numbers = sorted(p.name for p in tree.find_all(self.marker))
        if numbers != sorted(f"{self.prefix}{n}" for n in range(1, count + 1)):
            raise QueryRejected(Reason.PARAMETERS, "Use only ? as a placeholder.")
        if any(has_bound_key(n, self.marker) for n in tree.find_all(exp.Ordered, exp.Group)):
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
        self._bind(tree, params)
        return tree.sql(dialect=self.dialect), reads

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
            if kind in self.known:
                if kind is exp.DataType and node.this not in self.types:
                    raise QueryRejected(Reason.FORBIDDEN_ACTION, "This data type is not allowed.")
                continue
            if isinstance(node, exp.Func):
                name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
                if isinstance(node, exp.Anonymous) and name.lower() in self.named:
                    continue
                raise QueryRejected(
                    Reason.FORBIDDEN_FUNCTION, f"Function {name.lower()} is not allowed."
                )
            raise QueryRejected(Reason.FORBIDDEN_ACTION, f"{kind.__name__} is not allowed.")

    def _check_tables(self, tree: exp.Expression) -> None:
        ctes = {self._table_name(c.args["alias"].this) for c in tree.find_all(exp.CTE)}
        for name in ctes:
            # A CTE must not wear the name of a real table: out of its scope it would mean that table.
            if name in self.relations or name.startswith(self.reserved):
                raise no_access(name)
        for table in tree.find_all(exp.Table):
            extra = {k for k, v in table.args.items() if v} - {"this", "alias", "db", "joins"}
            if not isinstance(table.this, exp.Identifier) or extra:
                raise QueryRejected(Reason.FORBIDDEN_ACTION, "Only plain tables can be read.")
            name, schema = self._table_name(table.this), table.args.get("db")
            if schema is None and name in ctes:
                table.set("is_cte", True)
            elif name not in self.policy.columns or (
                schema is not None and not self._is_own_schema(schema)
            ):
                raise no_access(name)

    def _qualify(self, table: exp.Table) -> None:
        if table.args.pop("is_cte", False):
            return
        name = self._table_name(table.this)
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
            self._table_name(t.this): [] for t in tree.find_all(exp.Table) if not t.args.get("is_cte")
        }
        known = {t: dict.fromkeys(c, "text") for t, c in self.all_columns.items()}
        try:
            copy = tree.copy()
            full = qualify(copy, schema=known, dialect=self.dialect, validate_qualify_columns=False)
            scopes = traverse_scope(full)
        except (SqlglotError, RecursionError, KeyError, AttributeError):
            return {name: () for name in reads}
        stars = bool(tree.find(exp.Star)) and any(
            not isinstance(s.parent, exp.Count) for s in tree.find_all(exp.Star)
        )
        for scope in scopes:
            for column in scope.columns:
                source = scope.sources.get(column.table)
                table = self._table_name(source.this) if isinstance(source, exp.Table) else None
                if table not in reads or column.name not in self.all_columns[table]:
                    continue
                if column.name not in self.policy.columns[table]:
                    if stars:
                        continue  # "*" simply leaves the closed columns out
                    raise no_access(f"{table}.{column.name}")
                if column.name not in reads[table]:
                    reads[table].append(column.name)
        return {name: tuple(columns) for name, columns in reads.items()}


def no_access(what: str) -> QueryRejected:
    return QueryRejected(Reason.FORBIDDEN_DATA, f"Access to {what} is not allowed.")


def plain(value):
    """Values as SQLite would give them: numbers, text and nothing else."""
    if isinstance(value, Decimal):
        return int(value) if value.is_finite() and value == value.to_integral_value() else float(value)
    if isinstance(value, datetime.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, datetime.date | datetime.time):
        return value.isoformat()
    if isinstance(value, datetime.timedelta):  # MySQL's TIME, which may exceed a day
        seconds = int(abs(value).total_seconds())
        sign = "-" if value < datetime.timedelta(0) else ""
        return f"{sign}{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"
    if value is None or isinstance(value, bool | int | float | str | bytes):
        return value
    if isinstance(value, list | dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)
