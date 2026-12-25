"""Compare a plan with the question: nothing invented, nothing ignored."""

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from translate_to_sql.database.catalog import Catalog

from .intent import RANKING
from .links import SOLD_OUT
from .locale import t
from .text import SCALES, has_word, mentioned_values, mentions, months, normalize, numbers

_NEGATION = (
    r"(?<!\w)(?:هیچ|بدون|خالی|فاقد|ناقص|ن(?:دار|داشت|داده|کرد|شد|خرید|یست|گرفت|بود))"
    r"|\b(?:no|not|never|without|missing|empty)\b|n't"
)
_SUPERLATIVE = r"ترین|\b(?:highest|lowest|most|least|\w+est)\b"
_ORDERING = r"مرتب|ترتیب|(?<!\w)از \S+(?: \S+)? به \S+|\b(?:sort|sorted|rank|ranked|order(?:ed)? by|(?:high|low|new|old|larg|small)est first|(?:de|a)scending)\b"
_PRESENCE = r"(?<!\w)(?:دارند|دارد|دارای|داشته|ثبت کرده|موجود)|\b(?:has|have|with|known)\b"
_COUNTED = r"تعداد|چند|شمار|\b(?:how many|number of|count)\b"
_LOW = r"کمترین|پایین ?ترین|ارزان ?ترین|\b(?:lowest|least|fewest|cheapest|smallest)\b"
_HIGH = r"بیشترین|بالاترین|گران ?ترین|\b(?:highest|most|largest|biggest)\b"
_COUNT = r"تعداد|چند تا|how many|number of"
_LISTING = r"نشان|نمایش|فهرست|لیست|show|list"


def _not_asked(condition: str) -> str:
    return t(
        f"شرط «{condition}» در سؤال شما نیامده است.",
        f"Your question does not contain the condition \"{condition}\".",
    )


def _ignored(part: str) -> str:
    return t(
        f"«{part}» در سؤال آمده ولی در پرس‌وجو استفاده نشده است.",
        f"Your question mentions \"{part}\", but the query does not use it.",
    )


@dataclass(frozen=True)
class Problem:
    message: str  # for the user
    feedback: str  # English, for the model's second attempt
    must_ask: bool = False  # still there after the second attempt: ask, never run


def find_problems(plan: dict, question: str, catalog: Catalog) -> list[Problem]:
    """Problems worth a second attempt by the model."""
    return _Check(plan, question, catalog).problems()


def find_doubts(plan: dict, question: str, catalog: Catalog) -> list[Problem]:
    """Conditions on a real category value that the question does not name: a person decides."""
    text = normalize(question)
    stated = numbers(question)
    doubts = []
    for item in plan["filters"]:
        table, _, column = item["column"].partition(".")
        if (table, column) in catalog.values and item["op"] in ("=", "!="):
            for value in item["values"]:
                known = mentions(value, text) or value.isdigit() and float(value) in stated
                if not known:
                    doubts.append(
                        Problem(
                            t(
                                f"«{item['column']} {item['op']} {value}» برداشت مدل از سؤال است "
                                "و در متن شما نیامده.",
                                f"\"{item['column']} {item['op']} {value}\" is the model's reading; "
                                "your question does not say it.",
                            ),
                            f"The question does not name {item['column']} = {value}. "
                            "Remove it unless the question clearly means it.",
                        )
                    )
    return doubts


class _Check:
    def __init__(self, plan: dict, question: str, catalog: Catalog):
        self.plan, self.catalog, self.question = plan, catalog, question
        self.text = normalize(question)
        self.stated = numbers(question)
        if re.search(SOLD_OUT, self.text):
            self.stated.append(0.0)
        self.scales = {1.0} | {size for word, size in SCALES.items() if has_word(word, self.text)}
        self.months = months(question)
        self.used: set[float] = {float(plan["limit"])}
        self.used_months: set[int] = set()
        self.found: list[Problem] = []

    def problems(self) -> list[Problem]:
        for item in self.plan["filters"]:
            self._condition(item)
        self._ignored_parts()
        self._shape()
        return self.found

    def _add(self, message: str, feedback: str, must_ask: bool = False) -> None:
        self.found.append(Problem(message, feedback, must_ask))

    def _condition(self, item: dict) -> None:
        name, op = item["column"], item["op"]
        table, _, column = name.partition(".")
        shown = f"{name} {op} {t(' و ', ' and ').join(item['values'])}".strip()
        if op in ("is_empty", "not_empty"):
            cue = _NEGATION if op == "is_empty" else f"{_PRESENCE}|{_NEGATION}"
            if not re.search(cue, self.text):
                self._add(
                    _not_asked(shown),
                    f"The question does not ask for {name} {op}. Remove it.",
                )
        elif (table, column) in self.catalog.values:
            self.used |= {float(v) for v in item["values"] if v.isdigit()}
        elif (table, column) in self.catalog.dates:
            for value in item["values"]:
                if not self._date(value, op):
                    self._add(
                        t(
                            f"تاریخ «{value}» در سؤال شما نیامده است. بازهٔ دقیق را بنویسید.",
                            f"The date {value} is not in your question. Give the exact period.",
                        ),
                        f"The date {value} is not in the question. Never invent dates.",
                        must_ask=True,
                    )
        else:
            for value in item["values"]:
                self._plain(name, shown, value)

    def _plain(self, name: str, shown: str, value: str) -> None:
        parsed = numbers(value)
        self.used |= set(parsed)
        if len(parsed) == 1 and re.fullmatch(r"[\d.,٬]+", normalize(value)):
            spare = list(self.stated)
            if self.plan["limit"] and self.plan["limit"] in spare:
                spare.remove(self.plan["limit"])  # that number already says how many rows
            if any(parsed[0] == n * s for n in spare for s in self.scales):
                return
            misread = [n for n in self.stated if not self._is_used(n)]
            self._add(
                t(
                    f"شرط «{shown}» با عددهای سؤال شما نمی‌خواند.",
                    f"The condition \"{shown}\" does not fit the numbers in your question.",
                )
                if misread
                else _not_asked(shown),
                f"The number {value} for {name} is not in the question. Remove or correct it.",
                must_ask=bool(misread),
            )
        elif normalize(value) not in self.text:
            self._add(
                t(
                    f"مقدار «{value}» در سؤال شما نیامده است. مقدار دقیق را بنویسید.",
                    f"The value \"{value}\" is not in your question. Write the exact value.",
                ),
                f"The text {value} is not in the question. Remove or correct it.",
                must_ask=True,
            )

    def _date(self, value: str, op: str) -> bool:
        if op == "in_year":
            year = numbers(value)
            self.used |= set(year)
            return bool(year) and year[0] in self.stated
        try:
            day = date.fromisoformat(value[:10])
        except ValueError:
            return False
        # "< 2025-01-01" may stand for the end of 2024, "> 2024-12-31" for the start of 2025.
        shift = {"<": -1, ">=": -1, ">": 1, "<=": 1}.get(op, 0)
        candidates = [day, day + timedelta(days=shift)]
        fits = [d for d in candidates if self._stated(d)]
        for d in fits:
            self.used |= {float(d.year), float(d.month), float(d.day)}
            self.used_months.add(d.month)
        return bool(fits)

    def _stated(self, day: date) -> bool:
        last = (day + timedelta(days=1)).day == 1
        if day.year not in self.stated:
            return False
        edge = day.day == 1 or last or day.day in self.stated
        if self.months:
            return day.month in self.months and edge
        year_edge = (day.month, day.day) in ((1, 1), (12, 31))
        return year_edge or (day.month in self.stated and edge)

    def _is_used(self, number: float) -> bool:
        return any(number * scale in self.used for scale in self.scales)

    def _ignored_parts(self) -> None:
        by_value: dict[str, list[str]] = {}
        for table, column, value in mentioned_values(self.question, self.catalog):
            by_value.setdefault(value, []).append(f"{table}.{column}")
        for value, columns in by_value.items():
            if not any(
                f["column"] in columns and value in f["values"] for f in self.plan["filters"]
            ):
                self._add(
                    _ignored(value),
                    f"The question mentions {value}, but no filter uses it. Add exactly this filter: "
                    f'{{"column": "{columns[0]}", "op": "=", "values": ["{value}"]}}',
                )
        for number in self.stated:
            if not self._is_used(number):
                shown = f"{number:.10g}" if 1900 <= number < 2100 else f"{number:,.10g}"
                self._add(
                    _ignored(shown),
                    f"The question states the number {number:.10g}, but the plan ignores it.",
                )
        if ignored := self.months - self.used_months:
            month = min(ignored)
            years = [int(n) for n in self.stated if 1900 <= n < 2100]
            feedback = f"The question names month {month}; filter the date with op between."
            if years:
                last = calendar.monthrange(years[0], month)[1]
                start = f"{years[0]}-{month:02}"
                feedback = (
                    "The question names a month. Replace the date filters by one with "
                    f'"op": "between", "values": ["{start}-01", "{start}-{last}"].'
                )
            self._add(
                t(
                    "ماه گفته‌شده در سؤال، در پرس‌وجو استفاده نشده است.",
                    "The query ignores the month in your question.",
                ),
                feedback,
            )

    def _shape(self) -> None:
        plan, text = self.plan, self.text
        function, ranked = plan["aggregate"], re.search(RANKING, text)
        empty = sum(f["op"] == "is_empty" for f in plan["filters"])
        if plan["without"] != "none" and len(re.findall(_NEGATION, text)) <= empty:
            # Every "not" of the question already belongs to an empty column.
            self._add(
                _not_asked(t(f"بدون {plan['without']}", f"without {plan['without']}")),
                'Nothing in the question asks for missing rows. Set without to "none".',
            )
        negative = plan["without"] != "none" or any(
            f["op"] in ("is_empty", "!=") or f["values"] in (["0"], ["false"]) for f in plan["filters"]
        )
        if not negative and (match := re.search(rf"{_NEGATION}\w*", text)):
            self._add(
                _ignored(match[0]),
                f'The question says "{match[0]}", but no part of the plan is negative. '
                "Use op is_empty for a missing value, or without for missing rows.",
            )
        if function != "none" and not plan["group_by"] and has_word("هر(?! دو)|به تفکیک|each|per", text):
            self._add(
                t(
                    "سؤال نتیجه را به تفکیک گروه می‌خواهد، ولی پرس‌وجو گروه‌بندی ندارد.",
                    "Your question asks for a result per group, but the query does not group.",
                ),
                "The question asks for a result per group, but group_by is empty.",
            )
        if function == "none" and (
            has_word(_COUNT, text) or has_word("چند", text) and not has_word(_LISTING, text)
        ):
            self._add(
                t(
                    "سؤال دربارهٔ تعداد است، ولی پرس‌وجو چیزی نمی‌شمارد.",
                    "Your question asks how many, but the query does not count.",
                ),
                "The question asks how many. Use aggregate count.",
            )
        amounts = [
            c.name
            for c in self.catalog.tables[plan["table"]].columns
            if re.fullmatch(r"quantity|qty|units", c.name, re.IGNORECASE)
        ]
        if function == "count" and amounts and has_word("چند عدد|units|pieces", text):
            self._add(
                t(
                    "سؤال دربارهٔ تعداد کالاست، ولی پرس‌وجو ردیف‌ها را می‌شمارد.",
                    "Your question asks for units, but the query counts rows.",
                ),
                "The question asks for units, not rows. Use aggregate sum with aggregate_column "
                f"{plan['table']}.{amounts[0]}.",
            )
        ranked_groups = ranked and plan["group_by"]
        if function == "count" and not (re.search(_COUNTED, text) or ranked_groups):
            self._add(
                t(
                    "سؤال فهرست می‌خواهد، ولی پرس‌وجو فقط می‌شمارد.",
                    "Your question asks for a list, but the query only counts.",
                ),
                'The question asks which rows, not how many. Set aggregate to "none".',
            )
        for words, allowed in (("میانگین|متوسط|average", ("avg",)), ("مجموع|جمع|total|sum", ("sum", "count"))):
            if has_word(words, text) and function not in allowed:
                self._add(
                    t(
                        "محاسبهٔ خواسته‌شده با محاسبهٔ پرس‌وجو یکی نیست.",
                        "The query calculates something else than your question asks.",
                    ),
                    f"The question asks for {allowed[0]}, but aggregate is {function}.",
                )
        limit = plan["limit"]
        if limit and limit not in self.stated and not (limit == 1 and ranked):
            self._add(
                _not_asked(t(f"حداکثر {limit} ردیف", f"at most {limit} rows")),
                f"The question does not ask for {limit} rows. Set limit to 0.",
            )
        top = re.search(_SUPERLATIVE, text) and not re.search(_ORDERING, text)
        extreme = function in ("min", "max")  # "the highest price in each category"
        if top and not limit and not extreme and (function == "none" or plan["group_by"]):
            self._add(
                t(
                    "سؤال دربارهٔ «ترین» است، ولی همهٔ ردیف‌ها نمایش داده می‌شوند.",
                    "Your question asks for the top result, but the query shows all rows.",
                ),
                "The question asks for the top result. Set limit to 1, or to the number it states.",
            )
        low, high = re.search(_LOW, text), re.search(_HIGH, text)
        if bool(low) != bool(high) and plan["sort"] == ("highest" if low else "lowest"):
            self._add(
                t(
                    "ترتیب پرس‌وجو برعکس چیزی است که سؤال می‌خواهد.",
                    "The query sorts the opposite way from your question.",
                ),
                f'The question asks for the {"lowest" if low else "highest"}. Change sort.',
            )
        named = {plan["table"], plan["without"], plan["aggregate_column"].partition(".")[0]}
        named |= {c.partition(".")[0] for c in plan["group_by"]}
        named |= {f["column"].partition(".")[0] for f in plan["filters"]}
        for table in self.catalog.tables:
            if table not in named and has_word(re.escape(normalize(table)), text):
                self._add(
                    _ignored(table),
                    f"The question is about {table}, but the plan does not use that table. "
                    f"If {table} are counted, set table to {table}.",
                )
        if ranked and plan["sort"] == "none" and not extreme:
            self._add(
                t(
                    "سؤال ترتیب یا رتبه می‌خواهد، ولی پرس‌وجو مرتب نمی‌کند.",
                    "Your question asks for an order, but the query does not sort.",
                ),
                "The question asks for a ranking. Set sort to highest or lowest.",
            )
