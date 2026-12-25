"""What may be read, and how much work a query may do."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from translate_to_sql.database.schema import Schema

CREDENTIAL = re.compile(
    r"passw|passcode|pwd|secret|credential|api_?key|private_?key|token|salt(_|$)|رمز|گذرواژه",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AccessPolicy:
    """Allow list of readable columns per table. Anything not listed is denied."""

    columns: Mapping[str, frozenset[str]]

    @classmethod
    def from_schema(
        cls,
        schema: Schema,
        tables: Iterable[str] | None = None,
        hidden_columns: Iterable[str] = (),
    ) -> "AccessPolicy":
        """Open the named tables, or by default every table that holds no credentials.

        Columns that look like credentials stay closed even in a table named explicitly.
        """
        known = {table.name: table for table in schema.tables}
        hidden = set(hidden_columns)
        if missing := sorted(hidden - {f"{t.name}.{c.name}" for t in schema.tables for c in t.columns}):
            # A misspelled name must not leave a column open without anyone noticing.
            raise ValueError(f"These columns are not in the database: {', '.join(missing)}")
        if tables is None:
            chosen = [
                t for t in schema.tables if not any(CREDENTIAL.search(c.name) for c in t.columns)
            ]
        else:
            if unknown := sorted(set(tables) - set(known)):
                raise ValueError(f"These tables are not in the database: {', '.join(unknown)}")
            chosen = [known[name] for name in tables]
        return cls(
            {
                table.name: frozenset(
                    c.name
                    for c in table.columns
                    if not CREDENTIAL.search(c.name) and f"{table.name}.{c.name}" not in hidden
                )
                for table in chosen
            }
        )


def without_closed_views(
    policy: AccessPolicy,
    views: Mapping[str, Iterable[tuple[str | None, str | None]] | None],
    every_column: Mapping[str, frozenset[str]],
) -> AccessPolicy:
    """Close each view that reads something closed, or it would bring that back under a new name.

    `views` gives the (table, column) pairs behind each view. None as the table means a place
    outside the allowed schema, None as the column the whole row, and None for a view that its
    definition is unknown.
    """
    columns = dict(policy.columns)

    def is_open(table: str | None, column: str | None) -> bool:
        allowed = columns.get(table)
        if allowed is None:
            return False
        return column in allowed if column is not None else allowed == every_column[table]

    while closed := [
        name for name, reads in views.items()
        if name in columns and (reads is None or not all(is_open(*r) for r in reads))
    ]:  # fmt: skip
        for name in closed:  # a view over this one must be looked at again
            del columns[name]
    return AccessPolicy(columns)


@dataclass(frozen=True)
class Limits:
    seconds: float = 10
    rows: int = 1000
    result_columns: int = 200
    cell_chars: int = 2000
    result_chars: int = 5_000_000
    sql_chars: int = 10_000
    param_chars: int = 1000
    value_bytes: int = 500_000  # any single value SQLite builds or reads
