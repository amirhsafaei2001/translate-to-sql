"""First layer: the text must parse as exactly one SELECT.

This gives early, clear errors. It is not the only defence: the database connection
enforces the same rules independently.
"""

import logging
import math
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from .errors import QueryRejected, Reason
from .policy import Limits

# sqlglot logs the SQL text of unusual statements; queries may contain private values.
logging.getLogger("sqlglot").setLevel(logging.CRITICAL)

FORBIDDEN_NODES = (
    *(exp.DML, exp.DDL, exp.Drop, exp.Alter, exp.Command, exp.Pragma, exp.Attach, exp.Detach),
    *(exp.Set, exp.Into, exp.Lock, exp.Transaction, exp.Commit, exp.Rollback, exp.TruncateTable),
)


@dataclass(frozen=True)
class ValidSelect:
    tree: exp.Expression
    ctes: frozenset[str]


def ascii_lower(name: str) -> str:
    """Fold names the way SQLite does: ASCII letters only."""
    return "".join(c.lower() if c.isascii() else c for c in name)


def validate_select(sql: str, params: tuple | list, limits: Limits) -> ValidSelect:
    """Raise QueryRejected unless `sql` is one SELECT whose placeholders fit `params`."""
    check_text(sql, limits)
    try:
        statements = [s for s in sqlglot.parse(sql, read="sqlite") if s is not None]
    except (SqlglotError, RecursionError):
        raise QueryRejected(Reason.SYNTAX, "This is not a valid SQL query.") from None

    if not statements:
        raise QueryRejected(Reason.EMPTY, "The query is empty.")
    if len(statements) > 1:
        raise QueryRejected(Reason.MULTIPLE_STATEMENTS, "Only one statement is allowed.")
    root = statements[0]
    ctes, placeholders, forbidden = set(), 0, False
    allowed = isinstance(root, exp.Select | exp.SetOperation | exp.Subquery)
    for node in root.walk():
        if isinstance(node, FORBIDDEN_NODES):
            allowed, forbidden = False, True
        elif isinstance(node, exp.CTE):
            ctes.add(ascii_lower(node.alias))
        elif isinstance(node, exp.Parameter) or (isinstance(node, exp.Placeholder) and node.this):
            raise QueryRejected(Reason.PARAMETERS, "Use only ? as a placeholder.")
        elif isinstance(node, exp.Placeholder):
            placeholders += 1
        elif isinstance(node, exp.Ordered | exp.Group) and has_bound_key(node):
            raise QueryRejected(
                Reason.PARAMETERS, "A placeholder cannot stand for a column to sort or group by."
            )
    if not forbidden and isinstance(root, exp.Alias | exp.Condition):
        # Ordinary words parse as a bare expression, not as a statement.
        raise QueryRejected(Reason.SYNTAX, "This is not a valid SQL query.")
    if not allowed:
        raise QueryRejected(Reason.NOT_SELECT, "Only SELECT queries are allowed.")
    check_values(params, placeholders, limits)
    return ValidSelect(root, frozenset(ctes))


def check_text(sql: str, limits: Limits) -> None:
    if not sql.strip():
        raise QueryRejected(Reason.EMPTY, "The query is empty.")
    if len(sql) > limits.sql_chars:
        raise QueryRejected(
            Reason.TOO_LONG, f"The query is longer than {limits.sql_chars} characters."
        )
    if "\x00" in sql or not _is_unicode(sql):
        raise QueryRejected(Reason.SYNTAX, "The query contains an invalid character.")


def has_bound_key(clause: exp.Ordered | exp.Group, placeholder: type = exp.Placeholder) -> bool:
    """SQLite reads a bound sort or group key as a constant and silently ignores it."""
    keys = [clause.this] if isinstance(clause, exp.Ordered) else clause.expressions
    return any(
        key.find(placeholder) and not key.find(exp.Column, exp.Star, exp.AggFunc)
        for key in keys
    )


def check_values(params: tuple | list, placeholders: int, limits: Limits) -> None:
    if not isinstance(params, tuple | list):
        raise QueryRejected(Reason.PARAMETERS, "Parameters must be a list.")
    if len(params) != placeholders:
        raise QueryRejected(
            Reason.PARAMETERS,
            f"The query has {placeholders} placeholders but {len(params)} values were given.",
        )
    for value in params:
        if value is None:
            continue
        if isinstance(value, str):
            valid = len(value) <= limits.param_chars and _is_unicode(value)
        elif isinstance(value, int):
            valid = -(2**63) <= value < 2**63
        else:
            valid = isinstance(value, float) and math.isfinite(value)
        if not valid:
            raise QueryRejected(Reason.PARAMETERS, "A parameter has an unsupported value.")


def _is_unicode(text: str) -> bool:
    """False for lone surrogates, which JSON can carry but SQLite cannot store."""
    try:
        text.encode()
    except UnicodeEncodeError:
        return False
    return True
