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


# Persian words (regular expressions on normalized text) and the parts of English names they
# stand for, the likeliest first. General vocabulary, not that of one database.
GLOSSARY = (
    ("مشتری|مشتریان|خریدار|خریداران", "customer client buyer"),
    ("سفارش|سفارشات", "order purchase"),
    ("محصول|محصولات|کالا|اجناس|جنس", "product item good article"),
    ("دسته|دسته بندی", "category group"),
    ("شهر|شهرستان", "city town"),
    ("کشور", "country"),
    ("استان", "province state region"),
    ("وضعیت", "status state"),
    ("قیمت|بها", "price"),
    ("مبلغ|(?<!از )(?<!پر )(?<!کم )فروش|درآمد", "amount total revenue"),
    ("موجودی", "stock inventory balance"),
    ("هزینه", "fee cost charge expense"),
    ("تخفیف", "discount"),
    ("مالیات", "tax"),
    ("ایمیل", "email mail"),
    ("تلفن|موبایل", "phone mobile"),
    ("آدرس|نشانی", "address"),
    ("سن", "age"),
    ("جنسیت", "gender sex"),
    ("وزن", "weight"),
    ("رنگ", "color colour"),
    ("برند", "brand"),
    ("امتیاز", "rating score point"),
    ("بیمار|بیماران", "patient"),
    ("پزشک|پزشکان|دکتر|دکترها", "doctor physician"),
    ("نوبت|ویزیت", "appointment visit"),
    ("دارو", "medicine drug medication"),
    ("تجویز|نسخه", "prescription"),
    ("تخصص", "specialty speciality"),
    ("بیمه", "insurance"),
    ("کارمند|کارمندان|کارکنان|پرسنل", "employee staff worker"),
    ("حقوق|دستمزد", "salary wage"),
    ("بخش|دپارتمان", "department"),
    ("مدیر|مدیران", "manager"),
    ("پروژه", "project"),
    ("وظیفه|وظایف", "task"),
    ("دانشجو|دانشجویان|دانش آموز|دانش آموزان", "student pupil"),
    ("درس|دروس|دوره", "course lesson class"),
    ("استاد|اساتید|معلم|معلمان|مدرس", "teacher professor instructor"),
    ("نمره|نمرات", "grade score mark"),
    ("رشته", "major field"),
    ("کتاب", "book"),
    ("نویسنده|نویسندگان", "author writer"),
    ("ناشر|ناشران", "publisher"),
    ("ژانر", "genre"),
    ("عضو|اعضا|اعضای", "member"),
    ("امانت", "loan"),
    ("کاربر|کاربران", "user"),
    ("فاکتور", "invoice bill"),
    ("پرداخت", "payment"),
    ("تراکنش", "transaction"),
    ("حساب", "account"),
    ("تامین کننده|تامین کنندگان", "supplier vendor"),
    ("فروشنده|فروشندگان", "seller salesperson"),
    ("فروشگاه|شعبه|شعب", "store shop branch"),
    ("انبار", "warehouse"),
    ("خودرو|ماشین", "car vehicle"),
    ("راننده|رانندگان", "driver"),
    ("سفر", "trip"),
    ("بلیت|بلیط", "ticket"),
    ("مسافر|مسافران", "passenger"),
    ("هتل", "hotel"),
    ("اتاق", "room"),
    ("رزرو", "reservation booking"),
    ("نظر|نظرات", "review comment"),
)  # fmt: skip
SUFFIX = r"(?: ?(?:هایی|های|ها|ی|ای))?"  # plural and "a ... that"
_ONE = rf"\d+(?:\.\d+)?|{'|'.join(_WORDS)}"
_RANGE = re.compile(rf"(?<!\w)(بین|از|between|from) ({_ONE}) (تا|الی|و|to|and) ({_ONE}) ({'|'.join(SCALES)})(?!\w)")
_NOUN = "|".join(words for words, _ in GLOSSARY)


def normalize(text: str) -> str:
    """One spelling for letters, digits, half-spaces and spacing."""
    return re.sub(r"[\s\u200c]+", " ", text.translate(_LETTERS)).strip().lower()


def has_word(pattern: str, text: str) -> bool:
    """Whether one of the words occurs in normalized text as whole words."""
    return re.search(rf"(?<!\w)(?:{pattern})(?!\w)", text) is not None


def numbers(text: str) -> list[float]:
    """The numbers a text states, in digits or words. "یک" alone is an article, not a number."""
    text = re.sub(r"(?<=\d)[,٬،](?=\d{3})", "", normalize(text))
    # "بین یک تا سه میلیون" speaks of one million too.
    text = _RANGE.sub(lambda m: f"{m[1]} {m[2]} {m[5]} {m[3]} {m[4]} {m[5]}", text)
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
    if has_word(re.escape(name), text):
        return True
    # "مشتریان تهرانی", but not "رضا تهرانی": there it is a surname.
    noun = rf"(?:{_NOUN}){SUFFIX} "
    return re.search("[آ-ی]{3}$", name) is not None and has_word(f"{noun}{re.escape(name)}ی", text)


def mentioned_values(question: str, catalog: Catalog) -> list[tuple[str, str, str]]:
    """(table, column, value) for every known value that the question names."""
    text = normalize(question)
    return [
        (table, column, value)
        for (table, column), values in catalog.values.items()
        for value in values
        if len(value) > 1 and mentions(value, text)
    ]
