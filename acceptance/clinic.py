"""A second database for the third acceptance set: another subject, the same kinds of links.

It shows whether a correction helps in general or only on the sample shop.
"""

import random
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE doctors (id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, specialty TEXT NOT NULL, hired_on TEXT NOT NULL);
CREATE TABLE patients (id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, city TEXT NOT NULL, birth_date TEXT NOT NULL, insurance TEXT);
CREATE TABLE appointments (id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id),
    doctor_id INTEGER NOT NULL REFERENCES doctors(id), visit_date TEXT NOT NULL, status TEXT NOT NULL, fee INTEGER NOT NULL);
CREATE TABLE medicines (id INTEGER PRIMARY KEY, name TEXT NOT NULL, price INTEGER NOT NULL, stock INTEGER NOT NULL);
CREATE TABLE prescriptions (appointment_id INTEGER NOT NULL REFERENCES appointments(id),
    medicine_id INTEGER NOT NULL REFERENCES medicines(id), quantity INTEGER NOT NULL, PRIMARY KEY (appointment_id, medicine_id));
"""
FIRST = "سارا علی مریم رضا نرگس حسین لیلا امیر زهرا مهدی پریسا کیان".split()
LAST = "احمدی کریمی موسوی رضایی جعفری صادقی نوری کاظمی رحیمی عباسی".split()
SPECIALTIES = ("قلب", "پوست", "کودکان", "چشم", "داخلی")
CITIES = ("تهران", "مشهد", "کرج", "قم", "اهواز")
MEDICINES = ("استامینوفن", "آموکسی‌سیلین", "ایبوپروفن", "متفورمین", "لوزارتان", "امپرازول", "سرترالین",
             "آسپرین", "سفالکسین", "دیفن‌هیدرامین", "ویتامین D", "انسولین")  # fmt: skip


def build(path: Path) -> Path:
    rng = random.Random(5)

    def day(first: date, last: date) -> str:
        return (first + timedelta(days=rng.randrange((last - first).days))).isoformat()

    def person() -> str:
        return f"{rng.choice(FIRST)} {rng.choice(LAST)}"

    Path(path).unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        for i in range(1, 16):
            hired = day(date(2019, 1, 1), date(2025, 12, 1))
            db.execute("INSERT INTO doctors VALUES (?, ?, ?, ?)", (i, person(), rng.choice(SPECIALTIES), hired))
        for i in range(1, 121):
            city = rng.choices(CITIES, (9, 6, 4, 3, 2))[0]
            insurance = rng.choice(("تأمین اجتماعی", "سلامت", "نیروهای مسلح", None))
            born = day(date(1950, 1, 1), date(2020, 1, 1))
            db.execute("INSERT INTO patients VALUES (?, ?, ?, ?, ?)", (i, person(), city, born, insurance))
        for i, name in enumerate(MEDICINES, 1):
            db.execute("INSERT INTO medicines VALUES (?, ?, ?, ?)", (i, name, rng.randrange(20, 900) * 1000, rng.randrange(0, 400)))
        for i in range(1, 601):
            status = rng.choices(("completed", "scheduled", "cancelled", "no_show"), (7, 1, 2, 1))[0]
            row = (i, rng.randint(1, 120), rng.randint(1, 15), day(date(2023, 1, 1), date(2026, 1, 1)), status, rng.randrange(20, 90) * 10_000)
            db.execute("INSERT INTO appointments VALUES (?, ?, ?, ?, ?, ?)", row)
            if status == "completed":
                for medicine in set(rng.choices(range(1, 13), range(12, 0, -1), k=rng.randint(0, 3))):
                    db.execute("INSERT INTO prescriptions VALUES (?, ?, ?)", (i, medicine, rng.randint(1, 4)))
        db.commit()
    return Path(path)
