"""Link the words of a question to tables and columns, and correct a plan by them.

A small model understands the shape of a Persian question but often ties a word to the wrong
column of an English schema. Which column "شهر" means needs no model, so code decides it here.
Every correction needs one clear reading; whenever two are possible, the plan stays as it is.
"""

import calendar
import re
from dataclasses import dataclass, replace
from functools import cached_property

from translate_to_sql.database.catalog import Catalog
from translate_to_sql.database.schema import kind_of

from .text import GLOSSARY, SUFFIX, has_word, mentions, months, normalize, numbers

# Verbs and nouns that mean one kind of date.
DATE_WORDS = (
    ("ثبت ?نام|عضو شد|عضویت|عضو گ|register|registered|signed up|joined", "register registered registration signup joined join created member"),
    ("استخدام|hired", "hire hired employed joined start"),
    ("تولد|متولد|born", "birth born birthdate birthday dob"),
    ("تحویل در|موعد|سررسید|due", "due deadline"),
)
UNITS = (
    r"چند (?:عدد|تا|قلم) (?:کالا|محصول|جنس)|چند (?:عدد|تا|قلم)(?= \w+ ?(?:شده|رفته))|تعداد (?:کالا|اقلام|واحد)"
    r"|تعداد (?:فروش|فروخته)|چند عدد (?:فروخته|فروش|سفارش)"
    r"|units?|pieces|best ?selling|most sold"
)
ADDITIVE = {"amount", "total", "revenue", "fee", "cost", "sale", "quantity"}
SINGLE = r"(?:بزرگ|گران|کوچک|ارزان) ?ترین|یک سفارش|تک|largest|biggest|single"
NOT_HAVING = r" ?(?:خود |شان |را |ای )*(?:ندار|نداشت|نداده|نگرفت|ثبت نکرد|ثبت نشد|وارد نشد|خالی|مشخص نیست|نامشخص)"
SOLD_OUT = r"(?<!\w)(?:نا ?موجود(?!\w| ?نیست| ?نباش)|موجودی (?:ندار|نداشت)|موجود نیست)|\b(?:out of stock|sold out)\b"
_HIGH_FIRST = r"از (?:بیشترین|زیاد|گران ?ترین|گران|بالاترین|بالا|بزرگ ?ترین|بزرگ|جدید ?ترین|جدید) به|(?:highest|most|largest|newest) first|descending"
_LOW_FIRST = r"از (?:کمترین|کم|ارزان ?ترین|ارزان|پایین ?ترین|پایین|کوچک ?ترین|کوچک|قدیمی ?ترین|قدیمی) به|(?:lowest|least|smallest|oldest) first|ascending"
_LOW = r"کمترین|کم ?فروش|پایین ?ترین|ارزان ?ترین|کوچک ?ترین|lowest|least|fewest|cheapest|smallest"
_HIGH = r"بیشترین|پر ?فروش ?ترین|بالاترین|گران ?ترین|بزرگ ?ترین|highest|most|largest|biggest"
KNOWN_WORDS = frozenset(
    """تاریخ تاریخی روزی زمانی ثبت را رو به از در با و یا که این آن هر همه تمام ها های ی ای من برای تا هم نام ببر بگو بده بدهید
    نشان نمایش دهید فهرست لیست کن کنید است هست هستند بود بوده اند ام چیست چه چقدر چند چندتا کدام کدامند
    کیست کسانی کسی دارد دارند داریم داشته داشت داشتند شده شد می شود تعداد شمار مجموع مجموعا جمع میانگین
    متوسط بیشترین کمترین بالاترین پایین بالا ترین تر گران ارزان زیاد کم بیشتر کمتر اول آخر آخرین اولین
    مرتب ترتیب بر اساس حسب تفکیک ازای رتبه بندی مقایسه یک ماه سال روز تومان ریال عدد تا مورد لطفا
    show list give me the a an of in by for each per with which what who is are was were has have had do did
    how many much number total sum average highest lowest most least fewest top first last order sorted
    sort rank compare and or all from to than please month year""".split()
)
_EACH = r"هر|به تفکیک|بر ?حسب|به ازای هر|each|per|for every|for each"
_WHICH = r"کدام|چه|which|what"
_SPLIT = re.compile(r"[_\W]+|(?<=[a-z])(?=[A-Z])")


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if re.search(r"(?:s|x|ch|sh)es$", word):
        return word[:-2]
    return word[:-1] if word.endswith("s") and not word.endswith(("ss", "us", "is")) else word


def parts_of(name: str) -> list[str]:
    return [_singular(p.lower()) for p in _SPLIT.split(name) if p]


def with_words(catalog: Catalog, words: tuple[str, ...]) -> Catalog:
    """Add the user's own words, "word = table" or "word = table.column"."""
    names = {*catalog.tables} | {f"{t.name}.{c.name}" for t in catalog.tables.values() for c in t.columns}
    pairs = []
    for line in words:
        word, _, name = (part.strip() for part in line.partition("="))
        if not word or name not in names:
            # A misspelled name must not be ignored without anyone noticing.
            raise ValueError(f"This word has no table or column that may be read: {line}")
        pairs.append((word, name))
    return replace(catalog, words=tuple(pairs))


@dataclass(frozen=True)
class Term:
    """A word of the question and what it can only mean."""

    word: str
    start: int
    end: int
    name: str  # a table, or "table.column"
    is_table: bool


class Links:
    """The words of one question, tied to one database."""

    def __init__(self, question: str, catalog: Catalog):
        self.catalog, self.text = catalog, normalize(question)
        self.stated = numbers(question)
        self.months = months(question)
        self.tables = [t for t in catalog.tables.values() if t.kind == "table"]
        self.keys = {
            f"{t.name}.{c}"
            for t in self.tables
            for c in [
                *(c.name for c in t.columns if c.primary_key),
                *(c for link in t.links for c in link.columns),
            ]
        }
        self.kinds = {f"{t.name}.{c.name}": kind_of(c) for t in self.tables for c in t.columns}

    # --- what a word means

    @cached_property
    def terms(self) -> list[Term]:
        found = []
        own = [(re.escape(normalize(word)), None, name) for word, name in self.catalog.words]
        listed = [(words, english.split(), None) for words, english in GLOSSARY]
        for words, english, fixed in [*own, *listed, *self._names()]:
            name = fixed or self._meaning(english)
            if not name:
                continue
            for match in re.finditer(rf"(?<!\w)(?:{words}){SUFFIX}(?!\w)", self.text):
                if not any(match.start() < f.end and f.start < match.end() for f in found):
                    is_table = name in self.catalog.tables
                    found.append(Term(match[0], match.start(), match.end(), name, is_table))
        return sorted(found, key=lambda f: f.start)

    def _names(self) -> list[tuple[str, list[str], None]]:
        """The names of the database are words of the question as well."""
        last = {parts_of(t.name)[-1] for t in self.tables if parts_of(t.name)}
        last |= {parts_of(n.partition(".")[2])[-1] for n in self.kinds if n not in self.keys and parts_of(n.partition(".")[2])}
        return [
            (rf"{re.escape(w)}(?:s|es)?|{re.escape(w[:-1])}ies" if w.endswith("y") else rf"{re.escape(w)}(?:s|es)?", [w], None)
            for w in sorted(last)
            if len(w) > 2 and w not in ("name", "date", "number", "type", "code")
        ]

    def _meaning(self, english: list[str]) -> str | None:
        """The one table or column with such a name; None if there is none or a choice."""
        for word in english:
            exact = [t.name for t in self.tables if parts_of(t.name) == [word]]
            tables = exact or [t.name for t in self.tables if parts_of(t.name)[-1:] == [word]]
            if len(tables) == 1:
                return tables[0]
            if tables:
                return None
            columns = [n for n in self.kinds if n not in self.keys and word in parts_of(n.partition(".")[2])]
            exact = [n for n in columns if parts_of(n.partition(".")[2]) == [word]]
            if len(exact or columns) == 1:
                return (exact or columns)[0]
            if columns:
                return None
        return None

    @cached_property
    def date_column(self) -> str | None:
        """The date a verb such as "ثبت‌نام کرده" speaks of."""
        dates = [f"{t}.{c}" for t, c in self.catalog.dates]
        for words, english in DATE_WORDS:
            if re.search(rf"(?<!\w)(?:{words})", self.text):
                fits = [d for d in dates if set(english.split()) & set(parts_of(d.partition(".")[2]))]
                if len(fits) > 1:
                    named = {t.name for t in self.terms if t.is_table}
                    fits = [d for d in fits if d.partition(".")[0] in named]
                if len(fits) == 1:
                    return fits[0]
        return None

    @cached_property
    def quantity(self) -> str | None:
        """The column that counts units, if the question asks for units and not for rows."""
        if not has_word(UNITS, self.text) and not re.search(r"(?<!\w)(?:پر|کم) ?فروش", self.text):
            return None
        if has_word("موجودی|انبار|مبلغ|درآمد|stock|amount|revenue", self.text):
            return None
        found = [n for n in self.kinds if parts_of(n.partition(".")[2])[-1:] in (["quantity"], ["qty"], ["unit"])]
        return found[0] if len(found) == 1 else None

    # --- what the question groups by

    @cached_property
    def groups(self) -> list[str]:
        """Tables or columns the question wants one result for each of."""
        found, each_of = [], []
        ranked = re.search(rf"{_LOW}|{_HIGH}|پر ?فروش|کم ?فروش", self.text)
        for term in self.terms:
            before, after = self.text[: term.start].rstrip(), self.text[term.end :]
            each = re.search(rf"(?<!\w)(?:{_EACH})$", before)
            which = ranked and re.search(rf"(?<!\w)(?:{_WHICH})$", before)
            top = ranked and self._counted_before(before)
            first = ranked and not before and re.match(r" (?:را|که|با) ", after)
            best = re.search(r"(?<!\w)(?:پر|کم) ?فروش ?ترین$", before)
            order = not before and re.match(r" را (?:بر ?اساس|به ترتیب|از)", after)
            order = order or re.search(r"\b(?:rank|sort|order)(?: all)?(?: the)?$", before)
            if each or which or top or first or best or order:
                if term.name not in self.kinds or self.kinds[term.name] != "number":
                    (each_of if each else found).append(term.name)
        # "Which products have the highest price in each category": one result per category.
        return list(dict.fromkeys(each_of or found))[:2]

    @property
    def _each(self) -> bool:
        return has_word(_EACH, self.text)

    @cached_property
    def period(self) -> str | None:
        """"month" or "year", if the question wants one result for each."""
        for part, words in (("month", "ماه|month"), ("year", "سال|year")):
            if has_word(rf"(?:{_EACH}) (?:{words})", self.text):
                return part
        if has_word("ماهانه|ماهیانه|monthly", self.text):
            return "month"
        return "year" if has_word("سالانه|سالیانه|yearly|annually", self.text) else None

    def _counted_before(self, before: str) -> bool:
        word = before.rpartition(" ")[2]
        return bool(word) and len(numbers(word)) == 1

    # --- what the model is told

    def describe(self) -> str:
        """The links in one line, so that the model need not guess them."""
        lines = [f"{t.word} = {'table ' if t.is_table else ''}{t.name}" for t in self.terms if normalize(t.word) not in t.name]
        if self.date_column:
            lines.append(f"the date meant = {self.date_column}")
        return "; ".join(dict.fromkeys(lines))

    # --- corrections

    def correct(self, plan: dict) -> dict:
        """The plan with every link that the question settles."""
        plan = {**plan, "filters": [dict(f) for f in plan["filters"]], "group_by": list(plan["group_by"])}
        for step in (self._invented, self._dates, self._sold_out, self._missing, self._latest, self._calculation, self._measure, self._grouping, self._direction):
            step(plan)
        return plan

    @cached_property
    def understood(self) -> bool:
        """Whether code knows every word, so that nothing can hide behind an invented condition."""
        rest = list(self.text)
        for term in self.terms:
            rest[term.start : term.end] = " " * (term.end - term.start)
        words = re.findall(r"[^\W\d]+", "".join(rest))
        return all(w in KNOWN_WORDS or numbers(w) for w in words)

    def _invented(self, plan: dict) -> None:
        """Small models add conditions to a ranking that nobody asked for."""
        if not self.understood:
            return
        dates = {f"{t}.{c}" for t, c in self.catalog.dates}
        spare = [n for n in self.stated if n != plan["limit"]]
        kept = []
        for item in plan["filters"]:
            values = [str(v) for v in item["values"]]
            if item["op"] in ("is_empty", "not_empty"):
                asked = True  # grounding looks for the "without" of the question
            elif tuple(item["column"].split(".", 1)) in self.catalog.values:
                asked = any(mentions(v, self.text) or v.isdigit() and float(v) in spare for v in values)
            elif item["column"] in dates:
                asked = bool(self.months or spare)
            else:
                asked = bool(spare) or any(normalize(v) in self.text for v in values if v.strip())
            if asked:
                kept.append(item)
        plan["filters"] = kept

    def _dates(self, plan: dict) -> None:
        dates = {f"{t}.{c}" for t, c in self.catalog.dates}
        years = [int(n) for n in self.stated if 1900 <= n < 2100]
        if meant := self.date_column:
            # Two dates or two years: the question speaks of more than this one date.
            if len({f["column"] for f in plan["filters"] if f["column"] in dates}) == 1 and len(years) < 2:
                for item in plan["filters"]:
                    if item["column"] in dates:
                        item["column"] = meant
            plan["group_by"] = [self._moved(name, meant, dates) for name in plan["group_by"]]
        self._around_a_year(plan, dates, years)
        # One month of one year is a fixed range; small models write it in many wrong ways.
        days = [n for n in self.stated if n not in years and n <= 31]
        if len(self.months) != 1 or len(years) != 1 or has_word(r"قبل|بعد|پیش از|پس از|تا|before|after|until|since", self.text):
            return
        used = {f["column"] for f in plan["filters"] if f["column"] in dates}
        if len(used) != 1 or days and any(f"-{int(d):02}" in str(f["values"]) for d in days for f in plan["filters"]):
            return
        month, column = min(self.months), used.pop()
        last = calendar.monthrange(years[0], month)[1]
        span = [f"{years[0]}-{month:02}-01", f"{years[0]}-{month:02}-{last}"]
        plan["filters"] = [f for f in plan["filters"] if f["column"] != column]
        plan["filters"].append({"column": column, "op": "between", "values": span})
        if not self.period:
            plan["group_by"] = [g for g in plan["group_by"] if not g.startswith(f"{column} by ")]

    def _around_a_year(self, plan: dict, dates: set[str], years: list[int]) -> None:
        """"After 2024" begins in 2025, "from 2024 on" in 2024."""
        if len(years) != 1 or self.months:
            return
        year = years[0]
        for words, op, first in (
            (rf"(?:بعد|پس) از (?:سال )?{year}|after {year}", ">=", year + 1),
            (rf"(?:قبل|پیش) از (?:سال )?{year}|before {year}", "<", year),
            (rf"از (?:سال )?{year} به بعد|از ابتدای (?:سال )?{year}|since {year}|from {year} on(?:wards)?", ">=", year),
            (rf"تا (?:پایان|آخر|انتهای) (?:سال )?{year}|(?:until|by) the end of {year}", "<", year + 1),
        ):
            if has_word(words, self.text):
                used = {f["column"] for f in plan["filters"] if f["column"] in dates}
                own = [d for d in dates if d.startswith(f"{plan['table']}.")]
                column = used.pop() if len(used) == 1 else self.date_column or (own[0] if len(own) == 1 else None)
                if column and not used:
                    plan["filters"] = [f for f in plan["filters"] if f["column"] != column]
                    plan["filters"].append({"column": column, "op": op, "values": [f"{first}-01-01"]})
                return

    def _missing(self, plan: dict) -> None:
        """"بیمه ندارند" is an empty cell; "سفارشی ندارند" is a table without rows for them."""
        optional = {f"{t.name}.{c.name}" for t in self.tables for c in t.columns if c.nullable}
        for term in self.terms:
            before, after = self.text[: term.start].rstrip(), self.text[term.end :]
            no = re.match(NOT_HAVING, after) or re.search(r"(?<!\w)(?:بدون|فاقد|without|no|without any)$", before)
            if term.name in optional and no and not self._named_value(term.name):
                plan["filters"] = [f for f in plan["filters"] if f["column"] != term.name]
                plan["filters"].append({"column": term.name, "op": "is_empty", "values": []})
            elif term.is_table and no and plan["without"] == "none" and term.name != plan["table"]:
                neighbours = {link.ref_table for link in self.catalog.tables[term.name].links}
                if plan["table"] in neighbours:
                    plan["without"] = term.name
                    plan["filters"] = [f for f in plan["filters"] if not f["column"].startswith(f"{term.name}.")]

    def _named_value(self, name: str) -> bool:
        values = self.catalog.values.get(tuple(name.split(".", 1)), ())
        return any(mentions(v, self.text) for v in values)

    def _latest(self, plan: dict) -> None:
        """"آخرین سفارش در چه تاریخی": the latest or earliest date itself."""
        late, early = has_word("آخرین|جدیدترین|جدید ترین|latest|last|newest", self.text), has_word("اولین|قدیمی ?ترین|earliest|first|oldest", self.text)
        if late == early or not has_word("چه (?:تاریخی|روزی|زمانی)|کی|when|what date|which date", self.text) or self.groups:
            return
        named = [t.name for t in self.terms if t.is_table]
        dates = [f"{t}.{c}" for t, c in self.catalog.dates if named and t == named[0]]
        column = self.date_column or (dates[0] if len(dates) == 1 else None)
        if column:
            plan |= {"table": column.partition(".")[0], "aggregate": "max" if late else "min",
                     "aggregate_column": column, "group_by": [], "sort": "none", "limit": 0}  # fmt: skip

    @staticmethod
    def _moved(name: str, meant: str, dates: set[str]) -> str:
        column, by, part = name.partition(" by ")
        return f"{meant}{by}{part}" if by and column in dates else name

    def _sold_out(self, plan: dict) -> None:
        """"ناموجود" is a stock of zero, not an empty cell."""
        if re.search(SOLD_OUT, self.text) and (stock := self._meaning(["stock", "inventory"])) in self.kinds:
            plan["filters"] = [f for f in plan["filters"] if f["column"] != stock]
            plan["filters"].append({"column": stock, "op": "=", "values": ["0"]})

    def _calculation(self, plan: dict) -> None:
        if plan["aggregate"] == "none":
            self._listing(plan)
        if plan["aggregate"] == "none":
            return
        # "Best selling" alone may also mean money, so then a sum stays what it is.
        explicit = has_word(f"{UNITS}|تعداد|number", self.text)
        if self.quantity and (plan["aggregate"] == "count" or plan["aggregate"] == "sum" and explicit):
            plan |= {"aggregate": "sum", "aggregate_column": self.quantity}
            return
        # "The city with the highest sales" adds the orders up; it does not look for one order.
        single = has_word(SINGLE, self.text)
        additive = set(parts_of(plan["aggregate_column"].partition(".")[2])) & ADDITIVE
        ranked = self.groups and not self._each and has_word(f"{_LOW}|{_HIGH}", self.text)
        if ranked and additive and not single and plan["aggregate"] in ("max", "min"):
            plan["aggregate"] = "sum"
        total = has_word("مجموع|جمع|کل (?:مبلغ|فروش|درآمد|هزینه|موجودی)|(?:مبلغ|فروش|درآمد|هزینه) کل|total|sum", self.text)
        mean = has_word("میانگین|متوسط|معدل|average|mean", self.text)
        if total != mean and self.kinds.get(plan["aggregate_column"]) == "number" and plan["aggregate_column"] not in self.keys:
            plan["aggregate"] = "sum" if total else "avg"

    def _listing(self, plan: dict) -> None:
        """A plan without a calculation: either it needs one, or it must not group."""
        table, _, column = plan["sort_column"].partition(".")
        owners = [g for g in self.groups if g in self.catalog.tables and g != table]
        amounts = set(parts_of(column)) & ADDITIVE
        if owners and amounts and plan["sort"] != "none" and not has_word(SINGLE, self.text):
            # "The customers with the highest order amount": each has many orders, so add them up.
            plan |= {"aggregate": "sum", "aggregate_column": plan["sort_column"], "sort_column": "aggregate"}
        elif not self.groups and not self.period and not has_word("تعداد|چند|چقدر|how many|how much|number", self.text):
            plan["group_by"] = []

    def _measure(self, plan: dict) -> None:
        """The number the question names is the one to calculate or sort by."""
        named = list(dict.fromkeys(t.name for t in self.terms if self.kinds.get(t.name) == "number" and t.name not in self.keys))
        if len(named) != 1:
            return
        filtered = {f["column"] for f in plan["filters"]}
        if plan["aggregate"] in ("sum", "avg", "min", "max") and plan["aggregate_column"] != self.quantity:
            if named[0] not in filtered:
                plan["aggregate_column"] = named[0]
        elif plan["aggregate"] == "none" and plan["sort"] != "none" and named[0] not in filtered:
            plan["sort_column"] = named[0]

    def _grouping(self, plan: dict) -> None:
        if plan["aggregate"] == "none":
            return
        wanted = [g for g in self.groups if g != self._counted(plan)]
        several = {f["column"] for f in plan["filters"] if f["op"] == "=" and len(f["values"]) > 1}
        if not wanted and len(several) == 1 and has_word("مقایسه|compare", self.text):
            wanted = list(several)  # compared values, one result for each
        if wanted:
            kept = [g for g in plan["group_by"] if g in several or " by " in g and self.period]
            new = [self._kept_or_key(name, plan["group_by"]) for name in wanted]
            plan["group_by"] = list(dict.fromkeys([*new, *kept]))[:2]
        if self.period and not any(g.endswith(f" by {self.period}") for g in plan["group_by"]):
            root = self._root(plan)
            dates = [f"{t}.{c}" for t, c in sorted(self.catalog.dates) if t == root]
            column = self.date_column or (dates[0] if len(dates) == 1 else None)
            if column:
                others = [g for g in plan["group_by"] if " by " not in g and g.partition(".")[0:3:2] and g not in dates]
                others = others if wanted or several else []
                plan["group_by"] = [*others[:1], f"{column} by {self.period}"]
        if plan["aggregate"] == "count" and (counted := self._counted(plan)):
            plan["table"] = counted

    def _root(self, plan: dict) -> str:
        measured = plan["aggregate"] not in ("none", "count")
        return plan["aggregate_column"].partition(".")[0] if measured else self._counted(plan) or plan["table"]

    def _counted(self, plan: dict) -> str | None:
        """The table whose rows are counted: "چند مشتری", "تعداد سفارش", "most orders"."""
        if plan["aggregate"] != "count":
            return None
        for term in self.terms:
            before = self.text[: term.start].rstrip()
            if term.is_table and re.search(r"(?<!\w)(?:چند|تعداد|شمار|بیشترین|کمترین|how many|number of|most|fewest|least)$", before):
                return term.name
        return None

    def _kept_or_key(self, name: str, current: list[str]) -> str:
        """The model's own column if it already stands for the wanted table, else its key."""
        if name not in self.catalog.tables:
            return name
        for column in current:
            table, _, part = column.partition(".")
            if table == name and re.search(r"name|title|نام|عنوان", part, re.IGNORECASE):
                break  # two rows may share a name, so the key is better
            if any(link.ref_table == name and link.columns == (part,) for link in self.catalog.tables[table].links):
                return column
        keys = [c.name for c in self.catalog.tables[name].columns if c.primary_key]
        if len(keys) == 1:
            return f"{name}.{keys[0]}"
        return next((c for c in current if c.startswith(f"{name}.")), f"{name}.{self.catalog.tables[name].columns[0].name}")

    def _direction(self, plan: dict) -> None:
        for low, high in ((_LOW_FIRST, _HIGH_FIRST), (_LOW, _HIGH)):
            is_low, is_high = (has_word(p, self.text) for p in (low, high))
            if is_low != is_high:
                if plan["sort"] != "none" or plan["aggregate"] != "none" and plan["group_by"]:
                    if plan["aggregate"] not in ("min", "max"):
                        plan["sort"] = "lowest" if is_low else "highest"
                        if plan["aggregate"] != "none":
                            plan["sort_column"] = "aggregate"
                return
