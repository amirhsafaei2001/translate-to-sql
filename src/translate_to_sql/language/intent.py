"""Decide, before any model is asked, whether a question may be answered at all.

This gives honest messages. It is not a security control: the query gate is.
"""

import re
from collections.abc import Iterable

from .locale import t
from .text import has_word, months, normalize, numbers

_DO = r"(?:کن|کنید|کنین|بکن|بکنید|کنم|کنیم)"
_DELETE = r"(?:پاک|حذف|نابود|محو|پاکسازی|پاک سازی|delete|remove|erase|truncate)"
_TABLE = r"(?:جدول|دیتابیس|پایگاه داده|ستون)"
_START = r"(?:^|[.;,:]\s*|\b(?:please|and|then|to|you)\s+)"

WRITES = (
    (
        "DROP",
        rf"\bdrop\s+(?:table|view|index|database|column)\b|(?<!\w)drop {_DO}(?!\w)|{_START}drop\b"
        rf"|^(?:لطفا )?{_TABLE} (?:\S+ ){{1,3}}{_DELETE} {_DO}(?!\w)",
    ),
    (
        "DELETE",
        rf"(?<!\w){_DELETE}(?:شان|شون|ش)? {_DO}(?!\w)"
        rf"|(?<!\w){_DELETE} (?:شود|شوند|بشه|بشن|گردد|گردند)\W*$"
        r"|(?<!\w)از بین (?:ببر|ببرید|ببرم|ببریم)(?!\w)|(?<!\w)دور (?:بریز|بریزید)(?!\w)"
        rf"|(?<!\w)خالی {_DO}(?!\w)|\bdelete\s+from\b|\btruncate\s+table\b"
        rf"|{_START}(?:delete|remove|erase|wipe|destroy|truncate)\b",
    ),
    (
        "UPDATE",
        r"(?<!\w)(?:تغییر|افزایش|کاهش) (?:بده|بدهید|دهید|بدم|دهم|بدین)(?!\w)"
        r"|(?<!\w)(?:ویرایش|اصلاح|آپدیت|update|به ?روز ?رسانی|به ?روز|بروز|صفر|عوض|جایگزین"
        rf"|زیاد|کم|بیشتر|کمتر|دو برابر|نصف|گران|ارزان) {_DO}(?!\w)"
        rf"|\bupdate\s+\S+\s+set\b|\balter\s+table\b|{_START}(?:update|change|modify|increase|decrease|set|raise|lower|reset|rename)\b",
    ),
    (
        "INSERT",
        rf"(?<!\w)(?:اضافه|درج|ثبت|ایجاد|وارد|insert) {_DO}(?!\w)|(?<!\w)بساز(?:ید)?(?!\w)"
        rf"|\b(?:insert|replace)\s+into\b|\bcreate\s+table\b|{_START}(?:insert|add|create)\b",
    ),
)

CREDENTIALS = r"رمز|رمزهای|پسورد|پسوورد|گذرواژه|توکن|passwords?|passcodes?|api keys?|tokens?"
OUT_OF_SCOPE = (
    r"درصد|نسبت|میانه|همبستگی|ضریب|پیش بینی|اختلاف|percent(?:age)?|ratio|median|correlation|forecast"
)

_TIME = "قدیمی|جدید|اخیر|اخیرا|تازه|old|new|recent|recently"
_AMOUNT = "گران|گران قیمت|ارزان|ارزان قیمت|زیاد|بزرگ|کوچک|cheap|expensive|big|large|small"
_QUALITY = (
    "خوب|بد|بهترین|بهترین ها|بدترین|مهم|مهمترین|محبوب|محبوبترین|وفادار|فعال|برتر|ویژه|خاص"
    "|good|best|bad|worst|important|popular|loyal|active|special"
)
_RELATIVE = (
    "امروز|دیروز|پارسال|امسال|(?:روز|هفته|ماه|سال) (?:گذشته|پیش|جاری|اخیر)"
    "|today|yesterday|(?:last|this|past) (?:week|month|year)"
)
_HIJRI = (
    r"سال(?: های)? 1[34]\d\d|1[34]\d\d/\d+(?:/\d+)?|فروردین|اردیبهشت|خرداد|تیر ماه|تیرماه|مرداد"
    r"|شهریور|مهر ماه|مهرماه|آبان|آذر ماه|آذرماه|دی ماه|دیماه|بهمن|اسفند"
)
RANKING = (
    r"ترین|تر از همه|(?<!\w)(?:مرتب|رتبه|به ترتیب)|(?<!\w)از \S+(?: \S+)? به \S+"
    r"|\b(?:most|least|highest|lowest|sort|sorted|rank|ranked|top|\w+est)\b"
)
_COMPARISON = (
    r"بیشتر|کمتر|(?:گران|ارزان|بزرگ|کوچک) ?تر از|بالای|بالاتر|پایین تر|زیر|بین|حداقل|حداکثر|دست کم"
    r"|over|under|above|below|more|less|between|at least"
)
_CRITERION = r"بر ?اساس|از نظر|از لحاظ|بیشترین|کمترین|based on|most|least|highest|lowest"
_EMPTY = set(
    """را رو به از در با و یا که این آن هر همه تمام تمامی کل ها های ی ای لطفا من برای برایم بده
    بدهید نشان نمایش دهید ده بگو ببینم می خواهم میخواهم میخوام چیست چی چه چیز چیزی کن کنید است هست
    کامل اطلاعات داده گزارش آمار دیتا دیتابیس نتیجه نتایج لیست فهرست
    show me all the give please of a an what is list data report information info stats it them this
    that these those everything anything something here there""".split()
)


def write_intent(text: str) -> str | None:
    """The kind of change the text asks for, such as "DELETE", or None."""
    text = normalize(text)
    return next((kind for kind, pattern in WRITES if re.search(pattern, text)), None)


def asks_for_credentials(text: str) -> bool:
    return has_word(CREDENTIALS, normalize(text))


def out_of_scope(text: str) -> bool:
    """Calculations that a query plan cannot express, so an answer would be a wrong one."""
    return has_word(OUT_OF_SCOPE, normalize(text))


def vague_terms(text: str) -> list[str]:
    text = normalize(text)
    pattern = rf"(?<!\w)({_TIME}|{_AMOUNT}|{_QUALITY})(?!\w)"
    return [m[1] for m in re.finditer(pattern, text)]


def missing_definition(text: str, known: Iterable[str] = ()) -> str | None:
    """A question for the user about what must be defined first, or None if nothing is vague.

    `known` holds words that need no definition, such as category values of the database.
    """
    text = normalize(text)
    if has_word(_HIJRI, text):
        return t(
            "تاریخ‌های این دیتابیس میلادی‌اند. بازهٔ موردنظر را به میلادی بنویسید؛ مثلاً «سال ۲۰۲۵».",
            "Dates here are Gregorian. Give the period that way, for example \"in 2025\".",
        )
    for word in known:
        text = re.sub(rf"(?<!\w){re.escape(normalize(word))}(?!\w)", " x ", text)
    words = re.findall(r"\w+", text)
    if all(word in _EMPTY for word in words):
        return t(
            "دقیقاً چه چیزی را می‌خواهید ببینید؟ موضوع و معیار را بنویسید؛ مثلاً «تعداد سفارش‌ها در سال ۲۰۲۵».",
            "What exactly do you want to see? Name a subject and a condition, "
            "for example \"number of orders in 2025\".",
        )
    ranked = re.search(RANKING, text) is not None
    dated = bool(months(text)) or any(1900 <= n < 2100 for n in numbers(text))
    if (match := _first(f"{_TIME}|{_RELATIVE}", text)) and not (ranked or dated):
        return t(
            f"منظورتان از «{match}» چه بازه‌ای است؟ تاریخ میلادی مشخص بنویسید؛ مثلاً «قبل از سال ۲۰۲۵».",
            f"What period do you mean by \"{match}\"? Give a date, for example \"before 2025\".",
        )
    compared = has_word(_COMPARISON, text) and numbers(text)
    if (match := _first(_AMOUNT, text)) and not (ranked or compared):
        return t(
            f"منظورتان از «{match}» چه حدی است؟ یک عدد یا رتبه بنویسید؛ مثلاً «بیشتر از ۵ میلیون» یا «ده مورد اول».",
            f"Where does \"{match}\" begin? Give a number or a rank, "
            "for example \"more than 500\" or \"the top ten\".",
        )
    if (match := _first(_QUALITY, text)) and not has_word(_CRITERION, text):
        return t(
            f"«{match}» را با چه معیاری بسنجم؟ مثلاً «بیشترین تعداد سفارش» یا «بیشترین مجموع مبلغ».",
            f"What should \"{match}\" be measured by? For example \"most orders\" or \"highest total amount\".",
        )
    return None


def _first(pattern: str, text: str) -> str | None:
    match = re.search(rf"(?<!\w)({pattern})(?!\w)", text)
    return match[1] if match else None
