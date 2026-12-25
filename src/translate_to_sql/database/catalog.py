"""What the language model may know: readable tables, their links and category values."""

import re
import time
from dataclasses import dataclass

from translate_to_sql.security import QueryFailed, QueryRejected

from .schema import Schema, Table, kind_of, quote

ISO_DATE = re.compile(r"\d{4}-\d\d-\d\d")
MAX_VALUES = 20
SAMPLE = 100
BUDGET = 20  # seconds for all samples of a database


@dataclass(frozen=True)
class Catalog:
    tables: dict[str, Table]  # readable tables, readable columns only
    values: dict[tuple[str, str], tuple[str, ...]]  # every value of columns with few of them
    dates: frozenset[tuple[str, str]]
    timed: frozenset[tuple[str, str]] = frozenset()  # date columns that also hold a time
    dialect: str = "sqlite"
    words: tuple[tuple[str, str], ...] = ()  # the user's own: (word, table or table.column)

    def describe(self) -> str:
        lines = ["Tables:"]
        for table in self.tables.values():
            columns = [self._column(table.name, c) for c in table.columns]
            lines.append(f"- {table.name}: " + "; ".join(columns))
        lines.append("Links:")
        for table in self.tables.values():
            for link in table.links:
                pairs = zip(link.columns, link.ref_columns, strict=True)
                lines += [f"- {table.name}.{a} = {link.ref_table}.{b}" for a, b in pairs]
        return "\n".join(lines)

    def _column(self, table: str, column) -> str:
        key = (table, column.name)
        kind = "date YYYY-MM-DD" if key in self.dates else column.type.lower() or "any"
        text = f"{column.name} ({kind}"
        if key in self.values:
            text += ", one of: " + "، ".join(self.values[key])
        if column.nullable:
            text += ", may be empty"
        return text + ")"


def _readable(view: Table, gate) -> bool:
    """A view over a closed table is closed as well; leave it out instead of offering it."""
    try:
        gate.check(f"SELECT * FROM {quote(view.name, gate.dialect)}")
    except (QueryRejected, QueryFailed):
        return False
    return True


def read_catalog(schema: Schema, gate) -> Catalog:
    """Sample the values through the gate, so hidden data can never reach a prompt.

    A slow or unreadable column is left without values; the rest still works.
    """
    tables, values, dates, timed = {}, {}, set(), set()
    deadline = time.monotonic() + BUDGET

    def rows(sql: str) -> tuple:
        if time.monotonic() > deadline:
            return ()
        try:
            return gate.run(sql).rows
        except QueryFailed:
            return ()

    for table in schema.tables:
        allowed = gate.policy.columns.get(table.name)
        if not allowed or table.kind == "view" and not _readable(table, gate):
            continue
        columns = tuple(c for c in table.columns if c.name in allowed)
        links = tuple(
            k
            for k in table.links
            if set(k.columns) <= allowed
            and set(k.ref_columns) <= gate.policy.columns.get(k.ref_table, frozenset())
        )
        tables[table.name] = Table(table.name, table.kind, columns, links)
        for column in columns:
            key, kind = (table.name, column.name), kind_of(column)
            name, source = (quote(n, gate.dialect) for n in (column.name, table.name))
            if gate.dialect == "postgres" and kind == "boolean":
                values[key] = ("true", "false")
            elif gate.dialect != "sqlite" and kind == "date":
                dates.add(key)
                if any(k in column.type.upper() for k in ("TIMESTAMP", "DATETIME")):
                    timed.add(key)
            elif kind in ("number", "boolean") and not column.primary_key:
                sql = f"SELECT min({name}), max({name}), count(DISTINCT {name}) FROM {source}"
                if rows(f"{sql} WHERE {name} IS NOT NULL") == ((0, 1, 2),):
                    values[key] = ("0", "1")  # a yes/no column
            elif kind in ("text", "date"):  # SQLite keeps dates as text, whatever the type says
                sql = f"SELECT DISTINCT {name} FROM {source} WHERE {name} IS NOT NULL"
                found = [str(v) for (v,) in rows(f"{sql} LIMIT {SAMPLE}")]
                if found and all(ISO_DATE.match(v) for v in found):
                    dates.add(key)
                    if any(len(v) > 10 for v in found):
                        timed.add(key)
                elif 0 < len(found) <= MAX_VALUES:
                    values[key] = tuple(found)
    return Catalog(tables, values, frozenset(dates), frozenset(timed), gate.dialect)
