"""Explain a query in Persian or English, from the SQL itself. The model has no part in this,
so the explanation also holds for SQL the user edited."""

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.tokens import TokenType

from .locale import t

COMPARISONS = {
    exp.EQ: ("{} برابر {} باشد", "{} is {}"),
    exp.NEQ: ("{} به‌جز {} باشد", "{} is not {}"),
    exp.GT: ("{} بیشتر از {} باشد", "{} is more than {}"),
    exp.GTE: ("{} {} یا بیشتر باشد", "{} is {} or more"),
    exp.LT: ("{} کمتر از {} باشد", "{} is less than {}"),
    exp.LTE: ("{} {} یا کمتر باشد", "{} is {} or less"),
}
CALCULATIONS = {
    exp.Count: ("تعداد", "number of"),
    exp.Sum: ("مجموع", "sum of"),
    exp.Avg: ("میانگین", "average of"),
    exp.Min: ("کمترین", "lowest"),
    exp.Max: ("بیشترین", "highest"),
}


@dataclass(frozen=True)
class Operation:
    name: str  # SQL keyword
    detail: str  # the part of the SQL it covers
    meaning: str


def explain(sql: str, params: tuple, dialect: str = "sqlite") -> tuple[tuple[Operation, ...], str]:
    """Operations in reading order, and one paragraph. `sql` must be validated."""
    tree = sqlglot.parse_one(_with_values(sql, params, dialect), read=dialect)
    if len(list(tree.find_all(exp.Table))) == 1:
        for column in tree.find_all(exp.Column):
            column.set("table", None)  # one table: repeating its name is noise
    operations = _operations(tree, dialect)
    return operations, " ".join(f"{o.meaning}." for o in operations)


def _with_values(sql: str, params: tuple, dialect: str) -> str:
    """For display only: the text with its bound values. This text is never run."""
    parts, position, values = [], 0, iter(params)
    for token in sqlglot.tokenize(sql, read=dialect):
        if token.token_type is TokenType.PLACEHOLDER:
            parts += [sql[position : token.start], _literal(next(values), dialect)]
            position = token.end + 1
    return "".join([*parts, sql[position:]])


def _literal(value, dialect: str) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, str):
        if dialect == "mysql":
            value = value.replace("\\", "\\\\")
        return "'" + value.replace("'", "''") + "'"
    return str(int(value)) if isinstance(value, bool) else repr(value)


def _operations(tree: exp.Expression, dialect: str) -> tuple[Operation, ...]:
    if isinstance(tree, exp.Subquery):
        return _operations(tree.this, dialect)
    if isinstance(tree, exp.SetOperation):
        name = type(tree).__name__.upper()
        text = t("نتیجهٔ دو پرس‌وجو را با هم ترکیب می‌کند", "Combine the results of two queries")
        return (*_operations(tree.left, dialect), Operation(name, name, text), *_operations(tree.right, dialect))
    found = []

    def add(name: str, node, meaning: str) -> None:
        detail = node if isinstance(node, str) else node.sql(dialect=dialect)
        found.append(Operation(name, detail, meaning))

    if with_ := tree.args.get("with_"):
        names = t("، ", ", ").join(c.alias for c in with_.expressions)
        add("WITH", with_, t(f"ابتدا نتیجهٔ موقت {names} را می‌سازد", f"First build {names}"))
    source = tree.args.get("from_")
    shown = "، ".join(e.sql(dialect=dialect) for e in tree.expressions)
    origin = t(" از {}", " from {}").format(_source(source.this)) if source else ""
    distinct = t(" بدون ردیف تکراری", ", without repeats") if tree.args.get("distinct") else ""
    meaning = t(
        f"{_outputs(tree)} را{origin} می‌خواند{distinct}", f"Read {_outputs(tree)}{origin}{distinct}"
    )
    add("SELECT", f"SELECT {shown}", meaning)
    if joins := tree.args.get("joins"):
        tables = t("، ", ", ").join(_source(j.this) for j in joins)
        text = "; ".join(j.sql(dialect=dialect).strip() for j in joins)
        add(
            "JOIN",
            text,
            t(f"ردیف‌های مرتبط را از {tables} پیوند می‌دهد", f"Match the related rows of {tables}"),
        )
    if where := tree.args.get("where"):
        add("WHERE", where, t("فقط ردیف‌هایی که {}", "Only rows where {}").format(_condition(where.this)))
    if group := tree.args.get("group"):
        add("GROUP BY", group, t("نتیجه به تفکیک {}", "One result per {}").format(_list(group.expressions, tree)))
    if having := tree.args.get("having"):
        add("HAVING", having, t("فقط گروه‌هایی که {}", "Only groups where {}").format(_condition(having.this)))
    if order := tree.args.get("order"):
        up = t("{} از کمترین به بیشترین", "{}, lowest first")
        down = t("{} از بیشترین به کمترین", "{}, highest first")
        keys = t("، سپس ", "; then by ").join(
            (down if o.args.get("desc") else up).format(_key(o.this, tree))
            for o in order.expressions
        )
        add("ORDER BY", order, t("مرتب‌شده بر اساس {}", "Sorted by {}").format(keys))
    if limit := tree.args.get("limit"):
        add("LIMIT", limit, t("حداکثر {} ردیف", "At most {} rows").format(_value(limit.expression)))
    return tuple(found)


def _source(node: exp.Expression) -> str:
    if isinstance(node, exp.Table):
        return t(f"جدول {node.name}", node.name)
    return t("یک زیرپرس‌وجو", "a subquery")


def _outputs(tree: exp.Select) -> str:
    plain = any(isinstance(e, exp.Star) or isinstance(e.this, exp.Star) for e in tree.expressions
                if not e.find(exp.AggFunc))  # fmt: skip
    if len(tree.expressions) > 4 or plain:
        count = len(tree.expressions)
        return t("همهٔ ستون‌ها", "all columns") if plain else t(f"{count} ستون", f"{count} columns")
    return _list(tree.expressions, tree)


def _list(nodes: list[exp.Expression], tree: exp.Select) -> str:
    return t(" و ", " and ").join(_key(n, tree) for n in nodes)


def _key(node: exp.Expression, tree: exp.Select) -> str:
    """A sort or group key; a bare number means that output column."""
    if isinstance(node, exp.Literal) and not node.is_string:
        index = int(node.this) - 1
        if 0 <= index < len(tree.expressions):
            return _name(tree.expressions[index])
    return _name(node)


def _name(node: exp.Expression) -> str:
    if isinstance(node, exp.Alias | exp.Paren):
        return _name(node.this)
    if isinstance(node, exp.Column):
        return node.name if not node.table else f"{node.table}.{node.name}"
    if isinstance(node, exp.Cast | exp.Date | exp.TsOrDsToDate):
        return _name(node.this)
    for kind, words in CALCULATIONS.items():
        if isinstance(node, kind):
            word = t(*words)
            inside = node.this
            if isinstance(inside, exp.Distinct):
                return f"{word} {t('مقدارهای متفاوت', 'different')} {_name(inside.expressions[0])}"
            return f"{word} {t('ردیف‌ها', 'rows')}" if isinstance(inside, exp.Star) else f"{word} {_name(inside)}"
    text = node.sql(dialect="sqlite")
    column = node.find(exp.Column)
    if column and isinstance(node, exp.TimeToStr) or text.upper().startswith("STRFTIME"):
        if "'%Y-%m'" in text:
            return t("ماهِ {}", "month of {}").format(_name(column))
        if "'%Y'" in text:
            return t("سالِ {}", "year of {}").format(_name(column))
    return text


def _condition(node: exp.Expression) -> str:
    if isinstance(node, exp.And):
        return t("{} و {}", "{} and {}").format(_condition(node.left), _condition(node.right))
    if isinstance(node, exp.Or):
        return t("{} یا {}", "{} or {}").format(_condition(node.left), _condition(node.right))
    if isinstance(node, exp.Paren):
        return f"({_condition(node.this)})"
    if type(node) in COMPARISONS:
        found = node.left
        if isinstance(node, exp.GT) and isinstance(found, exp.StrPosition):
            text = t("{} شامل {} باشد", "{} contains {}")
            return text.format(_name(found.this), _value(found.args["substr"]))
        return t(*COMPARISONS[type(node)]).format(_name(found), _value(node.right))
    if isinstance(node, exp.Between):
        low, high = _value(node.args["low"]), _value(node.args["high"])
        return t("{} بین {} تا {} باشد", "{} is between {} and {}").format(_name(node.this), low, high)
    if isinstance(node, exp.In) and node.expressions:
        options = t(" یا ", " or ").join(map(_value, node.expressions))
        return t("{} یکی از {} باشد", "{} is {}").format(_name(node.this), options)
    if isinstance(node, exp.Is) and isinstance(node.expression, exp.Null):
        return t("{} خالی باشد", "{} is empty").format(_name(node.this))
    if isinstance(node, exp.Not):
        inner = node.this
        if isinstance(inner, exp.Is) and isinstance(inner.expression, exp.Null):
            return t("{} خالی نباشد", "{} is not empty").format(_name(inner.this))
        if isinstance(inner, exp.Exists):
            table = _source(inner.find(exp.Table))
            return t(f"در {table} ردیف مرتبطی نداشته باشند", f"nothing in {table} belongs to them")
        return t("این شرط برقرار نباشد: {}", "this is not true: {}").format(_condition(inner))
    return t("این شرط برقرار باشد: {}", "this is true: {}").format(node.sql(dialect="sqlite"))


def _value(node: exp.Expression) -> str:
    if isinstance(node, exp.Literal):
        if node.is_string:
            return t(f"«{node.this}»", f"\"{node.this}\"")
        return f"{int(node.this):,}" if node.this.isdigit() else node.this
    return _name(node)
