"""Turn a structured query plan into SQL.

The model only picks tables, columns, conditions and a calculation. Code writes the SQL,
finds the joins and binds every value, so invented names and wrong joins cannot occur.
"""

import re
from collections import deque

from translate_to_sql.database.catalog import Catalog
from translate_to_sql.database.schema import kind_of
from translate_to_sql.database.schema import quote as always_quote

COMPARE = ("=", "!=", ">", ">=", "<", "<=")
OPERATORS = (*COMPARE, "between", "contains", "in_year", "is_empty", "not_empty")
AGGREGATES = ("none", "count", "sum", "avg", "min", "max")
PARTS = (" by month", " by year")
# How each database writes what a plan needs. {0} is a column, ? a bound value.
WRITTEN = {
    "sqlite": {
        " by month": "strftime('%Y-%m', {0})", " by year": "strftime('%Y', {0})",
        "contains": "instr({0}, ?) > 0", "day": "date({0})",
    },
    "postgres": {
        " by month": "to_char({0}, 'YYYY-MM')", " by year": "to_char({0}, 'YYYY')",
        "contains": "strpos({0}, ?) > 0", "day": "CAST({0} AS date)",
    },
    "mysql": {
        " by month": "date_format({0}, '%Y-%m')", " by year": "date_format({0}, '%Y')",
        "contains": "instr({0}, ?) > 0", "day": "date({0})",
    },
}  # fmt: skip
MAX_LIMIT = 1000
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789.", "٬,")


_PREFIX = "\x00"  # marks a table prefix until it is known whether one is needed

# https://sqlite.org/lang_keywords.html
_KEYWORDS = frozenset(
    """abort action add after all alter always analyze and as asc attach autoincrement before begin
    between by cascade case cast check collate column commit conflict constraint create cross current
    current_date current_time current_timestamp database default deferrable deferred delete desc detach
    distinct do drop each else end escape except exclude exclusive exists explain fail filter first
    following for foreign from full generated glob group groups having if ignore immediate in index
    indexed initially inner insert instead intersect into is isnull join key last left like limit match
    materialized natural no not nothing notnull null nulls of offset on or order others outer over
    partition plan pragma preceding primary query raise range recursive references regexp reindex
    release rename replace restrict returning right rollback row rows savepoint select set table temp
    temporary then ties to transaction trigger unbounded union unique update using vacuum values view
    virtual when where window with without
    user analyse any array asymmetric authorization binary both concurrently false fetch freeze grant ilike
    lateral leading localtime localtimestamp only overlaps placing session_user similar some symmetric
    tablesample trailing true variadic verbose current_user current_role current_catalog""".split()
)
# Reserved in MySQL: information_schema.KEYWORDS of 8.4, and the words 9.x adds.
_MYSQL_KEYWORDS = frozenset(
    """accessible add all alter analyze and as asc asensitive before between bigint binary blob
    both by call cascade case change char character check collate column condition constraint
    continue convert create cross cube cume_dist current_date current_time current_timestamp
    current_user cursor database databases day_hour day_microsecond day_minute day_second dec
    decimal declare default delayed delete dense_rank desc describe deterministic distinct
    distinctrow div double drop dual each else elseif empty enclosed escaped except exists exit
    explain false fetch first_value float float4 float8 for force foreign from fulltext function
    generated get grant group grouping groups having high_priority hour_microsecond hour_minute
    hour_second if ignore in index infile inner inout insensitive insert int int1 int2 int3 int4
    int8 integer intersect interval into io_after_gtids io_before_gtids is iterate join
    json_table key keys kill lag last_value lateral lead leading leave left like limit linear
    lines load localtime localtimestamp lock long longblob longtext loop low_priority manual
    match maxvalue mediumblob mediumint mediumtext middleint minute_microsecond minute_second
    mod modifies natural not no_write_to_binlog nth_value ntile null numeric of on optimize
    optimizer_costs option optionally or order out outer outfile over parallel partition
    percent_rank precision primary procedure purge qualify range rank read reads read_write real
    recursive references regexp release rename repeat replace require resignal restrict return
    revoke right rlike row rows row_number schema schemas second_microsecond select sensitive
    separator set show signal smallint spatial specific sql sqlexception sqlstate sqlwarning
    sql_big_result sql_calc_found_rows sql_small_result ssl starting stored straight_join system
    table tablesample terminated then tinyblob tinyint tinytext to trailing trigger true undo
    union unique unlock unsigned update usage use using utc_date utc_time utc_timestamp values
    varbinary varchar varcharacter varying virtual when where while window with write xor
    year_month zerofill""".split()
)


def quote(name: str, dialect: str = "sqlite") -> str:
    """Quote only the names that need it, so that people can read the SQL."""
    # PostgreSQL turns unquoted names into lower case, so capitals need quotes there.
    plain = r"[a-z_][a-z0-9_]*" if dialect == "postgres" else r"[A-Za-z_][A-Za-z0-9_]*"
    if re.fullmatch(plain, name) and name.lower() not in (
        _MYSQL_KEYWORDS if dialect == "mysql" else _KEYWORDS
    ):
        return name
    return always_quote(name, dialect)


class PlanError(Exception):
    """The plan does not describe a query that can be built correctly."""


def plan_schema(catalog: Catalog) -> dict:
    """JSON schema that limits the model to names which exist."""
    tables = list(catalog.tables)
    columns = _column_names(catalog)
    dates = [f"{t}.{c}{part}" for t, c in sorted(catalog.dates) for part in PARTS]

    def choice(options):
        return {"type": "string", "enum": list(options)}

    def condition(names, operators, value):
        fields = {
            "column": choice(names),
            "op": choice(operators),
            "values": {"type": "array", "maxItems": 6, "items": value},
        }
        return {"type": "object", "properties": fields, "required": list(fields)}

    # Each kind of column accepts only the conditions and values that make sense for it.
    listed = [f"{t}.{c}" for t, c in catalog.values]
    dated = [f"{t}.{c}" for t, c in catalog.dates]
    numeric = [n for n in columns if _is_number(catalog, n) and n not in listed]
    free = [n for n in columns if n not in {*listed, *dated, *numeric}]
    empty = ("is_empty", "not_empty")
    text = {"type": "string", "maxLength": 60}
    conditions = [
        condition([f"{t}.{c}"], ("=", "!=", *empty), choice(values))
        for (t, c), values in catalog.values.items()
    ]
    for names, operators in (
        (sorted(dated), (*COMPARE, "between", "in_year", *empty)),
        (numeric, (*COMPARE, "between", *empty)),
        (free, ("=", "!=", "contains", *empty)),
    ):
        if names:
            conditions.append(condition(names, operators, text))
    fields = {
        "table": choice(tables),
        "aggregate": choice(AGGREGATES),
        "aggregate_column": choice(["*", *columns]),
        "group_by": {"type": "array", "maxItems": 2, "items": choice([*columns, *dates])},
        "filters": {"type": "array", "maxItems": 4, "items": {"anyOf": conditions}},
        "without": choice(["none", *tables]),
        "sort": choice(["none", "highest", "lowest"]),
        "sort_column": choice(["aggregate", *columns]),
        "limit": {"type": "integer"},
    }
    return {"type": "object", "properties": fields, "required": list(fields)}


def _column_names(catalog: Catalog) -> list[str]:
    return [f"{t.name}.{c.name}" for t in catalog.tables.values() for c in t.columns]


def _is_number(catalog: Catalog, name: str) -> bool:
    return any(
        kind_of(c) == "number"
        for t in catalog.tables.values()
        for c in t.columns
        if f"{t.name}.{c.name}" == name
    )


def tidy_plan(plan: dict, catalog: Catalog) -> dict:
    """Repair harmless habits of small models without changing the meaning.

    - A year where a date is needed: "< 2025" means "< 2025-01-01".
    - Two different days for one column: they are the ends of a range.
    - A join written as a filter ("products.category_id = categories.id"): code adds joins.
    - A condition that excludes nothing: no value, "*", or every value of the column.
    - An empty text instead of "is empty".
    - Empty keys of the table that must be missing anyway.
    """
    joins = {(name, name) for name in _column_names(catalog)}
    for table in catalog.tables.values():
        for link in table.links:
            for a, b in zip(link.columns, link.ref_columns, strict=True):
                pair = (f"{table.name}.{a}", f"{link.ref_table}.{b}")
                joins |= {pair, pair[::-1]}
    dates = {f"{t}.{c}" for t, c in catalog.dates}
    required = {
        f"{t.name}.{c.name}" for t in catalog.tables.values() for c in t.columns if not c.nullable
    }
    filters = []
    for item in plan["filters"]:
        column, op = item["column"], item["op"]
        values = [str(v).strip().translate(_DIGITS) for v in item["values"]]
        if op not in ("is_empty", "not_empty") and values in ([], ["*"]):
            continue
        if op == "is_empty" and column.startswith(f"{plan['without']}."):
            continue
        if op == "=" and len(values) == 1 and (column, values[0]) in joins:
            continue
        if op == "=" and values and not any(values) and column not in required:
            item, op = {**item, "op": "is_empty", "values": []}, "is_empty"  # "" means no value
            if item in filters:
                continue
        everything = catalog.values.get(tuple(column.split(".", 1)))
        if op == "=" and everything and column in required and set(everything) <= set(item["values"]):
            continue
        if column in dates and len(values) == 1 and re.fullmatch(r"\d{4}", values[0]):
            year = int(values[0])
            if op in ("<", ">="):
                item = {**item, "values": [f"{year}-01-01"]}
            elif op in (">", "<="):
                op = ">=" if op == ">" else "<"
                item = {**item, "op": op, "values": [f"{year + 1}-01-01"]}
            elif op == "=":
                item = {**item, "op": "in_year"}
        filters.append(item)
    for column in dates:
        days = [f for f in filters if f["column"] == column and f["op"] == "="]
        ends = sorted({v for f in days for v in f["values"]})
        if len(ends) == 2:
            filters = [f for f in filters if f not in days]
            filters.append({"column": column, "op": "between", "values": ends})
    tidy = {**plan, "filters": filters}
    if plan["aggregate"] in ("min", "max") and not plan["group_by"]:
        tidy |= {"sort": "none", "limit": 0}  # "the highest price" is already one value
    return tidy


def build_sql(plan: dict, catalog: Catalog) -> tuple[str, list]:
    try:
        return _Builder(plan, catalog).build()
    except (KeyError, TypeError, AttributeError) as error:
        raise PlanError(f"The plan is incomplete or malformed: {error}") from None


class _Builder:
    def __init__(self, plan: dict, catalog: Catalog):
        self.plan, self.catalog = plan, catalog
        self.written = WRITTEN[catalog.dialect]
        self.columns = {
            f"{t.name}.{c.name}": (t.name, c) for t in catalog.tables.values() for c in t.columns
        }
        self.used: list[str] = []  # tables the query needs, in order of appearance
        self.params: list = []

    def build(self) -> tuple[str, list]:
        plan = self.plan
        root, function = plan["table"], plan["aggregate"]
        if root not in self.catalog.tables or function not in AGGREGATES:
            raise PlanError("Unknown table or calculation.")
        measured = function not in ("none", "count")
        if measured:
            # Start from the measured table: joins from there never repeat a measured row.
            measure = self._column(plan["aggregate_column"])
            root = self._table(plan["aggregate_column"])
        groups = list(
            dict.fromkeys(part for name in plan["group_by"] for part in self._group(name))
        )
        if groups and function == "none":
            raise PlanError("Grouping needs a calculation.")
        filters = [f for i, f in enumerate(plan["filters"]) if f not in plan["filters"][:i]]
        fixed = [f["column"] for f in filters if f["op"] == "="]
        if len(fixed) != len(set(fixed)):
            raise PlanError(
                "Two filters contradict each other: one column cannot equal two values. "
                "Use one filter with several values."
            )
        single = {f["column"] for f in filters if f["op"] == "=" and len(f["values"]) == 1}
        if plan["sort"] != "none" and groups and set(plan["group_by"]) <= single:
            raise PlanError(
                "A filter already fixes the column in group_by, so there is only one group. "
                "Put the thing the question asks for into group_by, such as its name."
            )
        where = [self._condition(f) for f in filters]
        listing = function == "none"
        if plan["sort"] != "none" and not listing and not groups:
            raise PlanError(
                "A calculated value can only be ranked per group, but group_by is empty. Put the "
                "column whose groups are ranked into group_by, such as the name of the thing asked "
                "for, and set table to the table whose rows are counted."
            )
        direction = {"none": "", "highest": "DESC", "lowest": "ASC"}[plan["sort"]]
        order = ""
        if direction and listing:
            order = f" ORDER BY {self._column(plan['sort_column'])} {direction}"
        elif direction and groups:
            order = f" ORDER BY {len(groups) + 1} {direction}"
        joins, repeats = self._joins(root)
        if plan["without"] != "none":
            if plan["without"] in self.used:
                raise PlanError("without contradicts using columns of the same table.")
            where.append(self._without(root, plan["without"]))

        if listing:
            head = ", ".join(f"{_PREFIX}{self._quote(root)}.{self._quote(c.name)}" for c in self._own(root))
            head = ("DISTINCT " if repeats else "") + head
        else:
            if measured:
                if repeats:
                    raise PlanError("This combination would count some rows more than once.")
                value = f"{function}({measure})"
            else:
                value = self._count(root, repeats)
            head = ", ".join([*groups, value])
        sql = f"SELECT {head} FROM {self._quote(root)}{joins}"
        if where:
            sql += " WHERE " + " AND ".join(where)
        if groups:
            sql += " GROUP BY " + ", ".join(groups)
        limit = plan["limit"]
        if not isinstance(limit, int) or not 0 <= limit <= MAX_LIMIT:
            raise PlanError("The limit is out of range.")
        sql += order
        if limit and (listing or groups):
            sql += " LIMIT ?"
            self.params.append(limit)
        if not joins and plan["without"] == "none":
            sql = sql.replace(f"{_PREFIX}{self._quote(root)}.", "")
        return sql.replace(_PREFIX, ""), self.params

    def _quote(self, name: str) -> str:
        return quote(name, self.catalog.dialect)

    def _own(self, table: str):
        return self.catalog.tables[table].columns

    def _table(self, name: str) -> str:
        if name not in self.columns:
            raise PlanError(f"There is no column {name}.")
        return self.columns[name][0]

    def _column(self, name: str) -> str:
        table = self._table(name)
        if table not in self.used:
            self.used.append(table)
        return f"{_PREFIX}{self._quote(table)}.{self._quote(self.columns[name][1].name)}"

    def _group(self, name: str) -> list[str]:
        for suffix in PARTS:
            if name.endswith(suffix) and name not in self.columns:
                return [self.written[suffix].format(self._column(name.removesuffix(suffix)))]
        owner = self._identifies(name)
        label = owner and self._label(owner)
        if self.plan["aggregate"] == "count" and self.plan["table"] in (
            owner,
            self._table(name) if name == self._label(self._table(name)) else None,
        ):
            raise PlanError(
                f"Grouping {self.plan['table']} by {name} leaves one row per group. "
                "Set table to the table whose rows are counted."
            )
        # A bare key means nothing to a reader, so show the name it stands for as well.
        return [self._column(name)] + ([self._column(label)] if label else [])

    def _identifies(self, name: str) -> str | None:
        """The table whose rows this key column stands for, if it is a key."""
        table, column = self._table(name), self.columns[name][1]
        for link in self.catalog.tables[table].links:
            if link.columns == (column.name,):
                return link.ref_table
        keys = [c.name for c in self._own(table) if c.primary_key]
        return table if keys == [column.name] else None

    def _label(self, table: str) -> str | None:
        """The column that names a row, such as customers.full_name."""
        for column in self._own(table):
            if re.search(r"name|title|نام|عنوان", column.name, re.IGNORECASE):
                return f"{table}.{column.name}"
        return None

    def _count(self, root: str, repeats: bool) -> str:
        if not repeats:
            return "count(*)"
        keys = [c.name for c in self._own(root) if c.primary_key]
        if len(keys) != 1:
            raise PlanError("This combination would count some rows more than once.")
        return f"count(DISTINCT {_PREFIX}{self._quote(root)}.{self._quote(keys[0])})"

    def _condition(self, item: dict) -> str:
        column, op = self._column(item["column"]), item["op"]
        table, found = self.columns[item["column"]]
        if (table, found.name) in self.catalog.timed and op in (*COMPARE, "between"):
            column = self.written["day"].format(column)
        if op == "is_empty":
            return f"{column} IS NULL"
        if op == "not_empty":
            return f"{column} IS NOT NULL"
        values = [self._value(item["column"], v, op) for v in item["values"]]
        if not values or (op == "between") != (len(values) == 2) and op not in ("=", "!="):
            raise PlanError(f"The condition on {item['column']} has the wrong number of values.")
        self.params += values
        if op == "between":
            return f"{column} BETWEEN ? AND ?"
        if op == "contains":
            return self.written["contains"].format(column)
        if op == "in_year":
            return f"{self.written[' by year'].format(column)} = ?"
        if op not in COMPARE:
            raise PlanError(f"Unknown condition {op}.")
        if len(values) > 1:
            marks = ", ".join("?" * len(values))
            return f"{column} {'IN' if op == '=' else 'NOT IN'} ({marks})"
        return f"{column} {op} ?"

    def _value(self, name: str, raw: str, op: str):
        kind = kind_of(self.columns[name][1])
        text = str(raw).strip()
        if kind == "boolean" and self.catalog.dialect == "postgres":
            if text.lower() not in ("true", "false", "1", "0"):
                raise PlanError(f"{raw!r} is neither true nor false.")
            return text.lower() in ("true", "1")
        numeric = kind == "number" or kind == "boolean"
        if op == "in_year" or numeric and op != "contains":
            text = text.translate(_DIGITS)
            try:
                number = float(text)
            except ValueError:
                raise PlanError(f"{raw!r} is not a number.") from None
            if op == "in_year":
                return text
            return int(number) if number.is_integer() else number
        return text

    def _edges(self, table: str):
        """(neighbour, condition, may the neighbour have several rows per row of table)"""
        for owner in self.catalog.tables.values():
            for link in owner.links:
                pairs = list(zip(link.columns, link.ref_columns, strict=True))
                on = " AND ".join(
                    f"{self._quote(owner.name)}.{self._quote(a)} = {self._quote(link.ref_table)}.{self._quote(b)}"
                    for a, b in pairs
                )
                if owner.name == table:
                    yield link.ref_table, on, False
                elif link.ref_table == table:
                    yield owner.name, on, True

    def _joins(self, root: str) -> tuple[str, bool]:
        """Join every used table by its shortest path from the root."""
        came_from, queue = {root: None}, deque([root])
        while queue:
            here = queue.popleft()
            for there, on, many in self._edges(here):
                if there not in came_from:
                    came_from[there] = (here, on, many)
                    queue.append(there)
        path, repeats = [], False
        for table in self.used:
            if table not in came_from:
                raise PlanError(f"{table} is not linked to {root}.")
            steps = []
            while came_from[table] is not None and table not in [t for t, _ in path]:
                previous, on, many = came_from[table]
                steps.append((table, on))
                repeats |= many
                table = previous
            path += reversed(steps)
        return "".join(f" JOIN {self._quote(t)} ON {on}" for t, on in path), repeats

    def _without(self, root: str, other: str) -> str:
        for there, on, many in self._edges(root):
            if there == other and many:
                return f"NOT EXISTS (SELECT 1 FROM {self._quote(other)} WHERE {on})"
        # Products without orders: every order item belongs to an order, so items decide.
        for there, on, many in self._edges(root):
            if many and any(
                link.ref_table == other and all(c.name not in link.columns or not c.nullable for c in self._own(there))
                for link in self.catalog.tables[there].links
            ):
                return f"NOT EXISTS (SELECT 1 FROM {self._quote(there)} WHERE {on})"
        raise PlanError(f"{other} rows do not belong to {root}.")
