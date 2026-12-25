"""Read the structure of a SQLite file.

This is the only place that uses PRAGMA. It never runs SQL that came from a user or a
model. Table names come from the file, so they are always quoted.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path


class DatabaseError(Exception):
    """The database cannot be used. `shown`, if given, is for the user."""

    def __init__(self, message: str, shown: str | None = None):
        super().__init__(message)
        self.shown = shown


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    nullable: bool
    primary_key: bool


@dataclass(frozen=True)
class Link:
    """A foreign key."""

    columns: tuple[str, ...]
    ref_table: str
    ref_columns: tuple[str, ...]


@dataclass(frozen=True)
class Table:
    name: str
    kind: str  # "table" or "view"
    columns: tuple[Column, ...]
    links: tuple[Link, ...] = ()


@dataclass(frozen=True)
class Schema:
    tables: tuple[Table, ...]


def kind_of(column: Column) -> str:
    """number, boolean, date, text or other, from the declared type in any of the databases."""
    name = column.type.upper()
    if name.startswith(("INTERVAL", "POINT")):
        return "other"
    for kind, parts in (
        ("text", ("TEXT", "CHAR", "CLOB", "ENUM")),  # first, because ENUM contains NUM
        ("boolean", ("BOOL",)),
        ("date", ("DATE", "TIMESTAMP")),
        ("number", ("INT", "REAL", "NUM", "DEC", "FLOA", "DOUB", "SERIAL")),
    ):
        if any(part in name for part in parts):
            return kind
    return "other"


def quote(identifier: str, dialect: str = "sqlite") -> str:
    if dialect == "mysql":
        return "`" + identifier.replace("`", "``") + "`"
    return '"' + identifier.replace('"', '""') + '"'


def read_schema(path: Path) -> Schema:
    path = Path(path).resolve()
    if not path.is_file():
        raise DatabaseError("The database file does not exist.")
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)) as conn:
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA trusted_schema = OFF")
            listed = conn.execute("PRAGMA main.table_list").fetchall()
            found = {}
            for _, name, kind, *_ in sorted(listed, key=lambda row: row[1]):
                # Skip internal, virtual and shadow tables.
                if kind in ("table", "view") and not name.lower().startswith("sqlite_"):
                    found[name] = (kind, _columns(conn, name), _raw_links(conn, name))
    except sqlite3.Error:
        raise DatabaseError("The file is not a readable SQLite database.") from None
    return Schema(
        tuple(
            Table(name, kind, columns, _resolve(raw, columns, found))
            for name, (kind, columns, raw) in found.items()
        )
    )


def _columns(conn: sqlite3.Connection, table: str) -> tuple[Column, ...]:
    info = conn.execute(f"PRAGMA main.table_xinfo({quote(table)})").fetchall()
    return tuple(Column(c[1], c[2] or "", not (c[3] or c[5]), c[5] > 0) for c in info if c[6] != 1)


def _raw_links(conn: sqlite3.Connection, table: str) -> list[list[tuple]]:
    grouped: dict[int, list] = {}
    for key in conn.execute(f"PRAGMA main.foreign_key_list({quote(table)})"):
        grouped.setdefault(key[0], []).append(key)
    return [sorted(parts, key=lambda k: k[1]) for _, parts in sorted(grouped.items())]


def _resolve(raw: list[list[tuple]], own: tuple[Column, ...], found: dict) -> tuple[Link, ...]:
    """SQLite ignores case in names and lets a key omit the parent columns. Skip broken keys."""
    parents = {name.lower(): name for name in found}
    own_names = {c.name.lower(): c.name for c in own}
    links = []
    for parts in raw:
        parent = parents.get(parts[0][2].lower())
        if parent is None:
            continue
        columns = found[parent][1]
        names = {c.name.lower(): c.name for c in columns}
        targets = [part[4] for part in parts]
        if None in targets:
            targets = [c.name for c in columns if c.primary_key]
        if len(targets) == len(parts) and all(t.lower() in names for t in targets):
            links.append(
                Link(
                    tuple(own_names[part[3].lower()] for part in parts),
                    parent,
                    tuple(names[t.lower()] for t in targets),
                )
            )
    return tuple(links)
