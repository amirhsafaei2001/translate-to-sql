"""Persian and English text handling that does not depend on a model."""

import re

from translate_to_sql.database.catalog import Catalog

_LETTERS = str.maketrans(
    "يىكةۀ۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫",
    "ییکهه01234567890123456789.",
    "\u0654\u064b\u064c\u064d\u064e\u064f\u0650\u0651\u0652",
)

# Common English category values and the Persian or English word stems that name them.
VALUE_WORDS = {
    "cancelled": "لغو|کنسل|cancel",
    "canceled": "لغو|کنسل|cancel",
    "delivered": "تحویل|deliver",
    "shipped": "ارسال|ship",
    "returned": "مرجوع|برگشت|return",
    "refunded": "بازپرداخت|عودت|refund",
    "pending": "در انتظار|معلق|pending",
    "completed": "تکمیل|انجام شد|completed",
    "processing": "در حال پردازش|processing",
    "paid": "پرداخت شد|paid",
    "unpaid": "پرداخت ن|unpaid",
    "failed": "ناموفق|failed",
    "active": "فعال|active",
    "inactive": "غیر ?فعال|inactive",
    "female": "زن|خانم|مونث|female|women",
    "male": "مرد|آقا|مذکر|male|men",
    "cash": "نقد|cash",
    "card": "کارت|card",
    "online": "آنلاین|اینترنتی|online",
}

MONTHS = (
    "ژانویه|january|jan", "فوریه|february|feb", "مارس|march|mar", "آوریل|اوریل|april|apr",
    r"مه|ماه می|may(?= \d)|(?<=in )may", "ژوئن|june|jun", "ژوئیه|جولای|july|jul", "اوت|آگوست|اگوست|august|aug",
    "سپتامبر|september|sep", "اکتبر|october|oct", "نوامبر|november|nov", "دسامبر|december|dec",
)  # fmt: skip

_WORDS = {
    w: n
    for n, words in enumerate(
        "صفر,zero یک,یه,one دو,two سه,three چهار,four پنج,five شش,شیش,six هفت,seven هشت,eight "
        "nine ده,ten یازده دوازده سیزده چهارده پانزده شانزده هفده هجده نوزده".split()
    )
    for w in words.split(",")
}
_WORDS |= dict(zip("بیست سی چهل پنجاه شصت هفتاد هشتاد نود".split(), range(20, 100, 10)))
_WORDS |= dict(
    zip("صد دویست سیصد چهارصد پانصد ششصد هفتصد هشتصد نهصد".split(), range(100, 1000, 100))
)
SCALES = {
    **{"هزار": 1e3, "میلیون": 1e6, "ملیون": 1e6, "میلیارد": 1e9},
    **{"hundred": 1e2, "thousand": 1e3, "million": 1e6, "billion": 1e9},
}


def normalize(text: str) -> str:
    """One spelling for letters, digits, half-spaces and spacing."""
    return re.sub(r"[\s\u200c]+", " ", text.translate(_LETTERS)).strip().lower()


def has_word(pattern: str, text: str) -> bool:
    """Whether one of the words occurs in normalized text as whole words."""
    return re.search(rf"(?<!\w)(?:{pattern})(?!\w)", text) is not None


def numbers(text: str) -> list[float]:
    """The numbers a text states, in digits or words. "یک" alone is an article, not a number."""
    text = re.sub(r"(?<=\d)[,٬،](?=\d{3})", "", normalize(text))
    tokens = re.findall(r"\d+(?:\.\d+)?|[^\W\d_]+", text)
    found: list[float] = []
    total, current, joinable = 0.0, None, False  # joinable: "بیست" or "میلیون" may continue

    def flush():
        nonlocal total, current, joinable
        if current is not None or total:
            found.append(total + (current or 0))
        total, current, joinable = 0.0, None, False

    for i, token in enumerate(tokens):
        following = tokens[i + 1] if i + 1 < len(tokens) else ""
        if token in SCALES:
            total += (1 if current is None else current) * SCALES[token]
            current, joinable = None, True
        elif token[0].isdigit() or token in _WORDS:
            value = float(token) if token[0].isdigit() else float(_WORDS[token])
            if value == 1 and token[0] != "1" and following not in SCALES:
                flush()
                continue
            if following == "شنبه" or (i and tokens[i - 1] == "هر"):
                flush()
                continue
            joined = i and tokens[i - 1] in ("و", "and") and joinable
            if not joined:
                flush()
            current = (current or 0) + value
            joinable = token in _WORDS and value >= 20
        elif token in ("و", "and") and joinable and (following in _WORDS or following[:1].isdigit()):
            continue
        else:
            flush()
    flush()
    return found


def months(text: str) -> set[int]:
    text = normalize(text)
    return {n for n, words in enumerate(MONTHS, 1) if has_word(words, text)}


def mentions(value: str, text: str) -> bool:
    """Whether normalized text names a category value, literally or by a known synonym."""
    name = normalize(value)
    if name in VALUE_WORDS:
        return re.search(rf"(?<!\w)(?:{VALUE_WORDS[name]})", text) is not None
    return has_word(re.escape(name), text)


def mentioned_values(question: str, catalog: Catalog) -> list[tuple[str, str, str]]:
    """(table, column, value) for every known value that the question names."""
    text = normalize(question)
    return [
        (table, column, value)
        for (table, column), values in catalog.values.items()
        for value in values
        if len(value) > 1 and mentions(value, text)
    ]
