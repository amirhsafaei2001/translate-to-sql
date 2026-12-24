"""What the language model may know: readable tables, their links and category values."""

import re
from dataclasses import dataclass

from translate_to_sql.security import SQLiteGate

from .schema import Schema, Table, quote

ISO_DATE = re.compile(r"\d{4}-\d\d-\d\d")
MAX_VALUES = 20
SAMPLE = 100


@dataclass(frozen=True)
class Catalog:
    tables: dict[str, Table]  # readable tables, readable columns only
    values: dict[tuple[str, str], tuple[str, ...]]  # every value of columns with few of them
    dates: frozenset[tuple[str, str]]
    timed: frozenset[tuple[str, str]] = frozenset()  # date columns that also hold a time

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


def read_catalog(schema: Schema, gate: SQLiteGate) -> Catalog:
    """Sample the values through the gate, so hidden data can never reach a prompt."""
    tables, values, dates, timed = {}, {}, set(), set()
    for table in schema.tables:
        allowed = gate.policy.columns.get(table.name)
        if not allowed:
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
            kind, name = column.type.upper(), quote(column.name)
            if kind in ("INTEGER", "INT", "BOOLEAN") and not column.primary_key:
                source = f"{quote(table.name)} WHERE {name} IS NOT NULL"
                sql = f"SELECT min({name}), max({name}), count(DISTINCT {name}) FROM {source}"
                if gate.run(sql).rows == ((0, 1, 2),):
                    values[table.name, column.name] = ("0", "1")  # a yes/no column
            if "TEXT" not in kind and "CHAR" not in kind:
                continue
            sql = (
                f"SELECT DISTINCT {name} FROM {quote(table.name)} "
                f"WHERE {name} IS NOT NULL LIMIT {SAMPLE}"
            )
            found = [str(v) for (v,) in gate.run(sql).rows]
            if found and all(ISO_DATE.match(v) for v in found):
                dates.add((table.name, column.name))
                if any(len(v) > 10 for v in found):
                    timed.add((table.name, column.name))
            elif 0 < len(found) <= MAX_VALUES:
                values[table.name, column.name] = tuple(found)
    return Catalog(tables, values, frozenset(dates), frozenset(timed))
