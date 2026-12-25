"""Words of a question tied to tables and columns, and plans corrected by them."""

import tempfile
import unittest
from pathlib import Path

from acceptance.clinic import build as build_clinic
from sample.build import build
from translate_to_sql.engine import Engine
from translate_to_sql.language.grounding import find_problems
from translate_to_sql.language.intent import missing_definition
from translate_to_sql.language.links import Links, parts_of
from translate_to_sql.language.text import mentioned_values


def plan(table, **changes):
    base = {"status": "ok", "table": table, "aggregate": "none", "aggregate_column": "*", "group_by": [],
            "filters": [], "without": "none", "sort": "none", "sort_column": "aggregate", "limit": 0}  # fmt: skip
    return base | changes


class LinkCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.path = build(Path(folder.name) / "shop.db")
        cls.shop = Engine(cls.path, None).catalog
        cls.clinic = Engine(build_clinic(Path(folder.name) / "clinic.db"), None).catalog

    def meanings(self, question, catalog=None):
        return [t.name for t in Links(question, catalog or self.shop).terms]


class Words(LinkCase):
    def test_persian_words_find_english_names(self):
        self.assertEqual(self.meanings("مبلغ سفارش‌های مشتریان هر شهر"),
                         ["orders.total_amount", "orders", "customers", "customers.city"])  # fmt: skip
        self.assertEqual(self.meanings("دكترهاي بيمه", self.clinic), ["doctors", "patients.insurance"])
        self.assertEqual(self.meanings("کارمندان بخش مالی"), [])  # nothing of the kind here

    def test_two_possible_columns_are_left_to_the_model(self):
        # A name of a person exists in both tables, so the word settles nothing.
        self.assertEqual(self.meanings("full name", self.clinic), [])

    def test_names_of_other_styles(self):
        self.assertEqual(parts_of("CustomerOrders"), ["customer", "order"])
        self.assertEqual(parts_of("tbl_categories"), ["tbl", "category"])
        self.assertEqual(parts_of("address_status"), ["address", "status"])

    def test_the_users_own_words_come_first(self):
        engine = Engine(self.path, None, words=("طرف حساب = customers", "گردش = orders.total_amount"))
        self.assertEqual(self.meanings("گردش هر طرف حساب", engine.catalog), ["orders.total_amount", "customers"])
        with self.assertRaisesRegex(ValueError, "clients"):
            Engine(self.path, None, words=("مشتری = clients",))
        with self.assertRaises(ValueError):  # a closed table cannot be opened this way
            Engine(self.path, None, words=("کارکنان = staff_accounts",))

    def test_a_place_as_an_adjective_is_not_a_surname(self):
        def found(text):
            return {v for _, _, v in mentioned_values(text, self.shop)}

        self.assertEqual(found("چند مشتری تهرانی داریم؟"), {"تهران"})
        self.assertEqual(found("سفارش‌های رضا تهرانی"), set())


class Corrections(LinkCase):
    def correct(self, question, value, catalog=None):
        return Links(question, catalog or self.shop).correct(value)

    def test_the_date_a_verb_speaks_of(self):
        wrong = plan("customers", aggregate="count", group_by=["orders.order_date by year"])
        fixed = self.correct("در هر سال چند مشتری ثبت‌نام کرده‌اند؟", wrong)
        self.assertEqual(fixed["group_by"], ["customers.registered_on by year"])

    def test_one_month_is_a_range(self):
        wrong = plan("orders", aggregate="count", group_by=["orders.order_date by month"],
                     filters=[{"column": "orders.order_date", "op": "in_year", "values": ["2025"]}])  # fmt: skip
        fixed = self.correct("در ژوئن ۲۰۲۵ چند سفارش داشتیم؟", wrong)
        self.assertEqual(fixed["filters"][0]["values"], ["2025-06-01", "2025-06-30"])
        self.assertEqual(fixed["group_by"], [])
        for other in ("سفارش‌های قبل از ژوئن ۲۰۲۵", "سفارش‌های ژوئن تا اوت ۲۰۲۵"):
            self.assertEqual(self.correct(other, wrong)["filters"], wrong["filters"])

    def test_units_are_not_rows(self):
        rows = plan("products", aggregate="count", group_by=["categories.name"], sort="highest", limit=3)
        fixed = self.correct("سه دسته‌ای که بیشترین تعداد کالا از آن‌ها سفارش داده شده", rows)
        self.assertEqual((fixed["aggregate"], fixed["aggregate_column"]), ("sum", "order_items.quantity"))
        self.assertEqual(self.correct("هر دسته چند محصول دارد؟", rows)["aggregate"], "count")

    def test_what_is_ranked_and_which_way(self):
        wrong = plan("customers", aggregate="count", group_by=["orders.status"], sort="highest", limit=1)
        fixed = self.correct("کدام شهر کمترین تعداد سفارش را دارد؟", wrong)
        self.assertEqual((fixed["table"], fixed["group_by"], fixed["sort"]), ("orders", ["customers.city"], "lowest"))
        fixed = self.correct("کدام پزشک بیشترین نوبت را داشته؟", plan("patients", aggregate="count", group_by=["patients.city"], sort="lowest"), self.clinic)
        self.assertEqual((fixed["table"], fixed["group_by"], fixed["sort"]), ("appointments", ["doctors.id"], "highest"))

    def test_sold_out_is_zero(self):
        wrong = plan("products", filters=[{"column": "products.stock", "op": "is_empty", "values": []}])
        self.assertEqual(self.correct("کدام محصولات ناموجودند؟", wrong), wrong)  # another word form
        fixed = self.correct("محصولاتی که موجودی ندارند", wrong)
        self.assertEqual(fixed["filters"], [{"column": "products.stock", "op": "=", "values": ["0"]}])

    def test_a_right_plan_stays_as_it_is(self):
        right = plan("orders", aggregate="sum", aggregate_column="orders.total_amount",
                     group_by=["orders.customer_id"], sort="highest", limit=5)  # fmt: skip
        self.assertEqual(self.correct("پنج مشتری با بیشترین مجموع مبلغ سفارش", right), right)
        listing = plan("products", sort="highest", sort_column="products.price", limit=5)
        self.assertEqual(self.correct("پنج محصول با بیشترین قیمت", listing), listing)

    def test_invented_conditions_go_only_if_every_word_is_understood(self):
        price = {"column": "products.price", "op": "<", "values": ["1000000"]}
        status = {"column": "orders.status", "op": "!=", "values": ["pending"]}
        listing = plan("products", sort="highest", sort_column="products.price", limit=5, filters=[price])
        self.assertEqual(self.correct("پنج محصول گران‌قیمت اول را از گران به ارزان نشان بده", listing)["filters"], [])
        self.assertEqual(self.correct("پنج محصول ماندگار با بیشترین قیمت", listing)["filters"], [price])
        self.assertEqual(self.correct("پنج محصول زیر یک میلیون تومان", listing)["filters"], [price])
        ranking = plan("orders", aggregate="sum", aggregate_column="orders.total_amount", sort="highest",
                       group_by=["customers.id"], limit=5, filters=[status])  # fmt: skip
        self.assertEqual(self.correct("پنج مشتری با بیشترین مجموع مبلغ سفارش", ranking)["filters"], [])
        self.assertEqual(self.correct("پنج مشتری با بیشترین مجموع مبلغ سفارش موفق", ranking)["filters"], [status])

    def test_years_around_a_date(self):
        wrong = plan("customers", filters=[{"column": "customers.registered_on", "op": ">", "values": ["2024-01-01"]}])
        for question, op, day in (
            ("مشتریانی که بعد از سال ۲۰۲۴ ثبت‌نام کرده‌اند", ">=", "2025-01-01"),
            ("مشتریانی که قبل از سال ۲۰۲۴ ثبت‌نام کرده‌اند", "<", "2024-01-01"),
            ("مشتریانی که از سال ۲۰۲۴ به بعد ثبت‌نام کرده‌اند", ">=", "2024-01-01"),
            ("customers who registered after 2024", ">=", "2025-01-01"),
        ):
            with self.subTest(question):
                [item] = self.correct(question, wrong)["filters"]
                self.assertEqual((item["op"], item["values"]), (op, [day]))

    def test_what_is_missing(self):
        fixed = self.correct("بیمارانی که بیمه ندارند", plan("patients"), self.clinic)
        self.assertEqual((fixed["filters"][0]["column"], fixed["filters"][0]["op"]), ("patients.insurance", "is_empty"))
        self.assertEqual(self.correct("مشتریانی که هیچ سفارشی ندارند", plan("customers"))["without"], "orders")
        in_stock = plan("products", filters=[{"column": "products.stock", "op": ">", "values": ["0"]}])
        self.assertEqual(self.correct("محصولاتی که ناموجود نیستند", in_stock), in_stock)

    def test_a_missed_negation_is_never_silent(self):
        question = "سفارش‌هایی که تحویل نشده‌اند"
        self.assertTrue(find_problems(plan("orders"), question, self.shop))
        right = plan("orders", filters=[{"column": "orders.status", "op": "!=", "values": ["delivered"]}])
        self.assertEqual(find_problems(right, question, self.shop), [])

    def test_the_latest_date_and_the_highest_total(self):
        fixed = self.correct("آخرین سفارش در چه تاریخی ثبت شده است؟", plan("orders", limit=1))
        self.assertEqual((fixed["aggregate"], fixed["aggregate_column"], fixed["limit"]), ("max", "orders.order_date", 0))
        single = plan("orders", aggregate="max", aggregate_column="orders.total_amount", group_by=["customers.city"], sort="highest", limit=1)
        self.assertEqual(self.correct("کدام شهر بیشترین مبلغ سفارش را داشته؟", single)["aggregate"], "sum")
        for question in ("بزرگ‌ترین سفارش کدام شهر بوده است؟", "بیشترین مبلغ سفارش هر شهر"):
            self.assertEqual(self.correct(question, single)["aggregate"], "max")

    def test_a_listing_that_needs_a_sum_or_no_group(self):
        listed = plan("customers", sort="highest", sort_column="orders.total_amount", limit=4)
        fixed = self.correct("چهار مشتری که بیشترین مبلغ سفارش را داشته‌اند", listed)
        self.assertEqual((fixed["aggregate"], fixed["aggregate_column"], fixed["group_by"]),
                         ("sum", "orders.total_amount", ["customers.id"]))  # fmt: skip
        grouped = plan("appointments", group_by=["patients.city"])
        self.assertEqual(self.correct("نوبت‌های بیماران قم را نشان بده", grouped, self.clinic)["group_by"], [])
        self.assertIsNone(missing_definition("داروهای گران‌تر از ۶۰۰ هزار تومان"))
        self.assertIsNotNone(missing_definition("داروهای گران"))

    def test_two_readings_change_nothing(self):
        def where(column, *values, op="in_year"):
            return {"column": column, "op": op, "values": list(values)}

        for question, value in (
            ("سفارش‌های سال ۲۰۲۵ مشتریانی که در سال ۲۰۲۴ ثبت‌نام کردند",
             plan("orders", filters=[where("orders.order_date", "2025"), where("customers.registered_on", "2024")])),
            ("سه ماه پرفروش سال ۲۰۲۵",
             plan("orders", aggregate="sum", aggregate_column="orders.total_amount", limit=3,
                  group_by=["orders.order_date by month"], sort="highest")),
            ("کدام محصولات بیشترین قیمت را در هر دسته دارند؟",
             plan("products", aggregate="max", aggregate_column="products.price", group_by=["products.category_id"])),
            ("سفارش‌های ۵ مارس ۲۰۲۵", plan("orders", filters=[where("orders.order_date", "2025-03-05", op="=")])),
            ("چند شهر داریم؟", plan("customers", aggregate="count", group_by=["customers.city"])),
            ("مبلغ بزرگ‌ترین سفارش هر مشتری",
             plan("orders", aggregate="max", aggregate_column="orders.total_amount", group_by=["orders.customer_id"])),
        ):  # fmt: skip
            with self.subTest(question):
                self.assertEqual(self.correct(question, value), value)

    def test_rows_missing_two_tables_away(self):
        engine = Engine(self.path, None)
        from translate_to_sql.language.plan import build_sql

        sql, _ = build_sql(plan("products", without="orders"), engine.catalog)
        self.assertIn("NOT EXISTS (SELECT 1 FROM order_items", sql)
        self.assertEqual(engine.inspect(sql).kind, "ready")


if __name__ == "__main__":
    unittest.main()
