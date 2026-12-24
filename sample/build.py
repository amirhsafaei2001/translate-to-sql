"""Build the sample shop database. The same code always writes the same bytes.

All people, contact details and orders are synthetic. Dates are fixed, never "today".
Run: python -m sample.build
"""

import os
import random
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "shop.db"
ENGLISH_PATH = DEFAULT_PATH.with_name("shop-en.db")

SCHEMA = """
CREATE TABLE customers (
    id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL UNIQUE,
    city TEXT NOT NULL,
    email TEXT,
    phone TEXT NOT NULL,
    registered_on TEXT NOT NULL
);
CREATE TABLE categories (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE products (
    id INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id),
    name TEXT NOT NULL UNIQUE,
    price INTEGER NOT NULL CHECK (price > 0),
    stock INTEGER NOT NULL CHECK (stock >= 0),
    discontinued INTEGER NOT NULL CHECK (discontinued IN (0, 1))
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    order_date TEXT NOT NULL,
    status TEXT NOT NULL
        CHECK (status IN ('pending', 'shipped', 'delivered', 'cancelled', 'returned')),
    total_amount INTEGER NOT NULL
);
CREATE TABLE order_items (
    order_id INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price INTEGER NOT NULL CHECK (unit_price > 0),
    PRIMARY KEY (order_id, product_id)
);
-- Never on the allow list: security tests use it to prove that hidden tables stay hidden.
CREATE TABLE staff_accounts (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL
);
"""

# Category: (product, price in toman, stock)
PRODUCTS = {
    "کتاب": [
        ("شاهنامهٔ فردوسی", 890_000, 14), ("دیوان حافظ", 420_000, 0),
        ("بوف کور", 185_000, 33), ("کلیدر", 1_650_000, 0), ("سووشون", 240_000, 21),
    ],
    "دیجیتال": [
        ("لپ‌تاپ البرز", 48_500_000, 7), ("گوشی سپهر", 23_900_000, 18),
        ("هدفون آوا", 3_200_000, 26), ("تبلت نگار", 15_700_000, 0),
        ("ساعت هوشمند زمان", 6_800_000, 12),
    ],
    "لوازم خانگی": [
        ("جاروبرقی توفان", 9_400_000, 9), ("چای‌ساز گلدیس", 2_850_000, 30),
        ("یخچال زمهریر", 41_200_000, 4), ("اتوبخار نسیم", 3_650_000, 16),
        ("مایکروویو آذر", 7_900_000, 11),
    ],
    "پوشاک": [
        ("کت چرم تبریز", 5_400_000, 8), ("پیراهن کتان", 980_000, 45),
        ("شال ترمه", 1_250_000, 22), ("کفش پیاده‌روی", 2_300_000, 37),
        ("پالتوی پشمی", 4_700_000, 0),
    ],
    "مواد غذایی": [
        ("زعفران قائنات", 760_000, 60), ("پستهٔ رفسنجان", 890_000, 75),
        ("چای لاهیجان", 210_000, 120), ("برنج هاشمی", 1_450_000, 54),
        ("عسل سبلان", 540_000, 41),
    ],
    "ورزشی": [
        ("دوچرخهٔ کوهستان", 18_600_000, 5), ("توپ فوتبال", 650_000, 48),
        ("تردمیل خانگی", 32_400_000, 3), ("دمبل ۵ کیلویی", 720_000, 29),
        ("چادر مسافرتی", 2_950_000, 17),
    ],
    "صنایع دستی": [
        ("فرش دستباف نائین", 56_000_000, 2), ("قلمزنی اصفهان", 3_900_000, 13),
        ("سفال لالجین", 480_000, 38), ("خاتم شیراز", 1_700_000, 19),
        ("گلیم قشقایی", 6_200_000, 6),
    ],
    "اسباب‌بازی": [
        ("پازل ایران", 320_000, 52), ("قطار چوبی", 870_000, 0),
        ("عروسک دارا", 450_000, 34), ("لگوی شهر", 2_100_000, 15),
        ("ماشین کنترلی", 1_900_000, 23),
    ],
}  # fmt: skip
DISCONTINUED = {"کلیدر", "تبلت نگار", "پالتوی پشمی", "قطار چوبی", "لگوی شهر"}

CITIES = {"تهران": 34, "مشهد": 17, "اصفهان": 14, "شیراز": 11, "تبریز": 9, "رشت": 8, "یزد": 7}
FIRST = "آرش بهار پویا ترانه حمید دریا رضا زهرا سارا شهاب علی فاطمه کاوه لیلا مریم نادر نگین هومن یاسمن محمد".split()
LAST = "احمدی اکبری بهرامی جعفری حسینی رحیمی رستمی سلطانی شریفی صادقی عباسی قاسمی کریمی محمودی مرادی موسوی نوری یوسفی".split()

# The same shop in English: same shape, other goods, names, places and currency (euro).
PRODUCTS_EN = {
    "Books": [
        ("Atlas of Rivers", 48, 14), ("Paper Harbour", 16, 0), ("The Salt Road", 12, 33),
        ("Winter Grammar", 95, 0), ("Small Machines", 21, 21),
    ],
    "Electronics": [
        ("Falcon Laptop", 1290, 7), ("Pebble Phone", 640, 18), ("Echo Headphones", 89, 26),
        ("Slate Tablet", 415, 0), ("Orbit Watch", 179, 12),
    ],
    "Kitchen": [
        ("Cyclone Vacuum", 249, 9), ("Copper Kettle", 74, 30), ("Tall Fridge", 1080, 4),
        ("Steam Iron", 97, 16), ("Flat Microwave", 210, 11),
    ],
    "Clothing": [
        ("Leather Jacket", 185, 8), ("Linen Shirt", 39, 45), ("Wool Scarf", 28, 22),
        ("Walking Shoes", 110, 37), ("Winter Coat", 165, 0),
    ],
    "Groceries": [
        ("Saffron Tin", 14, 60), ("Pistachio Bag", 11, 75), ("Black Tea", 6, 120),
        ("Long Grain Rice", 9, 54), ("Mountain Honey", 17, 41),
    ],
    "Sports": [
        ("Mountain Bike", 720, 5), ("Match Football", 32, 48), ("Folding Treadmill", 860, 3),
        ("Dumbbell Pair", 44, 29), ("Trail Tent", 135, 17),
    ],
    "Crafts": [
        ("Handwoven Rug", 1450, 2), ("Engraved Tray", 125, 13), ("Clay Bowl", 23, 38),
        ("Inlaid Box", 68, 19), ("Striped Kilim", 295, 6),
    ],
    "Toys": [
        ("City Puzzle", 19, 52), ("Wooden Train", 34, 0), ("Rag Doll", 26, 34),
        ("Brick Castle", 78, 15), ("Remote Car", 59, 23),
    ],
}  # fmt: skip
DISCONTINUED_EN = {"Winter Grammar", "Slate Tablet", "Winter Coat", "Wooden Train", "Brick Castle"}
CITIES_EN = {"Lisbon": 34, "Porto": 17, "Lyon": 14, "Turin": 11, "Ghent": 9, "Basel": 8, "Malmo": 7}
FIRST_EN = "Ada Bruno Clara Dario Elena Felix Greta Hugo Irene Jonas Karin Luca Marta Nils Olga Pavel Rosa Simon Tessa Viktor".split()
LAST_EN = "Almeida Berger Costa Dubois Eriksen Fontana Gruber Hansen Ivanov Janssen Keller Lindqvist Moreau Novak Okafor Pereira Rossi Silva".split()


@dataclass(frozen=True)
class Shop:
    products: dict
    discontinued: set
    cities: dict
    first: list
    last: list
    cheap: int  # goods below this price sell more often


SHOPS = {
    "fa": Shop(PRODUCTS, DISCONTINUED, CITIES, FIRST, LAST, 1_000_000),
    "en": Shop(PRODUCTS_EN, DISCONTINUED_EN, CITIES_EN, FIRST_EN, LAST_EN, 50),
}

CUSTOMERS = 240
IDLE_CUSTOMERS = 9  # the last ones to be created never order
ORDERS = 2400
FIRST_DAY, LAST_DAY = date(2024, 1, 1), date(2025, 12, 31)
STATUS = {"delivered": 74, "shipped": 8, "pending": 5, "cancelled": 9, "returned": 4}


class Dice:
    """Uses only random(), whose sequence for a seed is stable across Python versions."""

    def __init__(self, seed: int):
        self._next = random.Random(seed).random

    def below(self, limit: int) -> int:
        return int(self._next() * limit)

    def chance(self, share: float) -> bool:
        return self._next() < share

    def pick(self, weights: dict):
        point = self._next() * sum(weights.values())
        for item, weight in weights.items():
            point -= weight
            if point < 0:
                return item
        return item

    def day(self, first: date, last: date) -> date:
        return first + timedelta(days=self.below((last - first).days + 1))


def _customers(dice: Dice, shop: Shop) -> list[tuple]:
    names = [f"{first} {last}" for first in shop.first for last in shop.last]
    rows = []
    for number in range(1, CUSTOMERS + 1):
        name = names.pop(dice.below(len(names)))
        email = None if dice.chance(0.12) else f"customer{number}@example.com"
        registered = dice.day(date(2023, 1, 1), date(2025, 6, 30)).isoformat()
        rows.append((number, name, dice.pick(shop.cities), email, f"0900000{number:04}", registered))
    return rows


def _products(shop: Shop) -> list[tuple]:
    rows = []
    for category, items in enumerate(shop.products.values(), 1):
        for name, price, stock in items:
            rows.append((len(rows) + 1, category, name, price, stock, int(name in shop.discontinued)))
    return rows


def _orders(
    dice: Dice, shop: Shop, customers: list[tuple], products: list[tuple]
) -> tuple[list, list]:
    active = customers[:-IDLE_CUSTOMERS]
    loyalty = {customer: 1 + dice.below(10) for customer in active}
    # Cheaper goods sell more often; the random part keeps rankings free of ties.
    demand = {p: (20 + dice.below(60)) * (3 if p[3] < shop.cheap else 1) for p in products}
    drafts = []
    for _ in range(ORDERS):
        customer = dice.pick(loyalty)
        day = dice.day(max(FIRST_DAY, date.fromisoformat(customer[5])), LAST_DAY)
        basket = {}
        for _ in range(1 + dice.below(4)):
            product = dice.pick(demand)
            basket[product[0]] = (1 + dice.below(3), product[3])
        drafts.append((day.isoformat(), customer[0], dice.pick(STATUS), basket))
    drafts.sort(key=lambda draft: draft[0])
    orders, items = [], []
    for number, (day, customer, status, basket) in enumerate(drafts, 1):
        total = sum(quantity * price for quantity, price in basket.values())
        orders.append((number, customer, day, status, total))
        items += [(number, product, *line) for product, line in sorted(basket.items())]
    return orders, items


def build(path: Path = DEFAULT_PATH, language: str = "fa") -> Path:
    """Write the database, replacing the file only once the new one is complete."""
    path, shop = Path(path), SHOPS[language]
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(path.name + ".new")
    draft.unlink(missing_ok=True)
    dice = Dice(1404)
    customers, products = _customers(dice, shop), _products(shop)
    orders, items = _orders(dice, shop, customers, products)
    tables = {
        "customers": customers,
        "categories": list(enumerate(shop.products, 1)),
        "products": products,
        "orders": orders,
        "order_items": items,
        "staff_accounts": [(1, "admin", "not-a-real-hash-1"), (2, "support", "not-a-real-hash-2")],
    }
    with closing(sqlite3.connect(draft)) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
        with db:
            for table, rows in tables.items():
                marks = ", ".join("?" * len(rows[0]))
                db.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
    os.replace(draft, path)
    return path


if __name__ == "__main__":
    print(build(DEFAULT_PATH))
    print(build(ENGLISH_PATH, "en"))
