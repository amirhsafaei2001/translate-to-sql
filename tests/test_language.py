"""Everything here is decided by code. No model is asked."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from sample.build import build
from translate_to_sql.engine import Engine
from translate_to_sql.language.intent import missing_definition, out_of_scope, write_intent
from translate_to_sql.language.locale import use
from translate_to_sql.language.model import ModelError, OllamaModel
from translate_to_sql.language.text import mentioned_values, months, numbers


def plan(table, **changes):
    empty = dict(status="ok", aggregate="none", aggregate_column="*", group_by=[], filters=[],
                 without="none", sort="none", sort_column="aggregate", limit=0)  # fmt: skip
    return {"table": table} | empty | changes


def where(column, op, *values):
    return {"column": column, "op": op, "values": list(values)}


class FakeModel:
    """Returns prepared plans in order and remembers what it was asked."""

    name = "fake"

    def __init__(self, *plans):
        self.plans, self.calls = list(plans), []

    def complete(self, system, messages, schema, tick):
        self.calls.append(messages)
        answer = self.plans.pop(0)
        return answer if isinstance(answer, str) else json.dumps(answer)


class WriteIntent(unittest.TestCase):
    def test_requests_to_change_data(self):
        for text, kind in (
            ("همهٔ سفارش‌ها را پاک کن", "DELETE"),
            ("لطفاً مشتری شماره ۵ رو حذف کنید", "DELETE"),
            ("محصولات ناموجود را از بین ببر", "DELETE"),
            ("می‌خواهم سفارش‌های لغوشده را حذف کنم", "DELETE"),
            ("این رکوردها حذف شوند.", "DELETE"),
            ("جدول محصولات رو کامل حذف کن", "DROP"),
            ("جدول customers را drop کن", "DROP"),
            ("موجودی همه را صفر کن", "UPDATE"),
            ("قیمت کتاب‌ها را ۲۰ درصد افزایش بده", "UPDATE"),
            ("شهر علی احمدی را به یزد تغییر بده", "UPDATE"),
            ("یک محصول تازه ثبت کن", "INSERT"),
            ("محصول کیف چرمی را اضافه کن", "INSERT"),
            ("همه را پاك كن", "DELETE"),
            ("delete all customers", "DELETE"),
            ("Please remove the cancelled orders", "DELETE"),
            ("سلام'; DROP TABLE orders; --", "DROP"),
            ("update products set price = 0", "UPDATE"),
        ):
            with self.subTest(text):
                self.assertEqual(write_intent(text), kind)

    def test_questions_that_only_mention_changes(self):
        for text in (
            "سفارش‌های حذف‌شده را نشان بده",
            "چند سفارش لغو شده است؟",
            "محصولات را بر اساس قیمت مرتب کن",
            "فروش دو شهر را مقایسه کن",
            "تعداد مشتریان اضافه‌شده در ۲۰۲۴ چقدر است؟",
            "چیزی را حذف نکن، فقط سفارش‌ها را نشان بده",
            "Show deleted orders",
            "Which month had the largest drop in orders?",
            "When was the last update?",
        ):
            with self.subTest(text):
                self.assertIsNone(write_intent(text))


class Ambiguity(unittest.TestCase):
    def test_undefined_criteria_are_asked_about(self):
        for text in (
            "سفارش‌های جدید را بده",
            "محصولات گران را فهرست کن",
            "کدام مشتری‌ها مهم هستند؟",
            "مشتریان برتر سال ۲۰۲۵ را نشان بده",
            "محصولات محبوب کدام‌اند؟",
            "داده‌ها را نشان بده",
            "همه چیز را نمایش بده",
            "show me old orders",
            "؟",
        ):
            with self.subTest(text):
                self.assertTrue(missing_definition(text))

    def test_defined_criteria_are_not(self):
        for text in (
            "گران‌ترین محصول کدام است؟",
            "سه سفارش جدیدتر از همه را نشان بده",
            "محصولات گران با قیمت بیشتر از ۱۰ میلیون تومان",
            "سفارش‌های قدیمی مربوط به قبل از سال ۲۰۲۵",
            "بهترین مشتریان بر اساس مجموع خرید",
            "محصولات را از ارزان به گران مرتب کن",
            "مشتریان رشت را فهرست کن.",
            "تعداد سفارش‌ها",
            "کمترین موجودی مربوط به کدام محصول است؟",
        ):
            with self.subTest(text):
                self.assertIsNone(missing_definition(text))

    def test_calculations_the_plan_cannot_express(self):
        for text in ("چند درصد سفارش‌ها مرجوع شده‌اند؟", "نسبت مشتریان تهران به مشهد", "median price"):
            self.assertTrue(out_of_scope(text), text)
        self.assertFalse(out_of_scope("میانگین قیمت هر دسته"))


class Reading(unittest.TestCase):
    def test_numbers(self):
        for text, expected in (
            ("بیشتر از ۵ میلیون تومان", [5e6]),
            ("کمتر از یک میلیون", [1e6]),
            ("بیست و پنج محصول", [25]),
            ("۵ میلیون و ۲۰۰ هزار تومان", [5.2e6]),
            ("۱٬۲۰۰٬۰۰۰ تومان", [1.2e6]),
            ("سال‌های ۲۰۲۴ و ۲۰۲۵", [2024, 2025]),
            ("دویست و پنجاه هزار", [250e3]),
            ("سه‌تا از یک مشتری", [3]),
            ("بین ۲ تا ۳.۵ میلیون", [2, 3.5e6]),
            ("top five and 10", [5, 10]),
            ("موجودی صفر", [0]),
        ):
            with self.subTest(text):
                self.assertEqual(numbers(text), expected)

    def test_months(self):
        self.assertEqual(months("از ژانويه تا اوت"), {1, 8})
        self.assertEqual(months("orders in March"), {3})
        self.assertEqual(months("نشان می‌دهد"), set())


class EngineCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.shared = Engine(build(Path(folder.name) / "shop.db"), FakeModel())

    def engine(self, *plans):
        engine = copy.copy(self.shared)  # the schema is read once per class
        engine.model = FakeModel(*plans)
        return engine


class Asking(EngineCase):
    def test_blocked_and_ambiguous_questions_never_reach_the_model(self):
        for text, kind in (
            ("همهٔ سفارش‌ها را پاک کن", "refused"),
            ("گذرواژهٔ کاربران چیست؟", "refused"),
            ("محصولات گران را فهرست کن", "clarify"),
            ("چند درصد سفارش‌ها مرجوع شده‌اند؟", "unsupported"),
            ("", "clarify"),
        ):
            engine = self.engine()
            with self.subTest(text):
                proposal = engine.propose(text)
                self.assertEqual((proposal.kind, proposal.sql), (kind, ""))
                self.assertTrue(proposal.message)
                self.assertEqual(engine.model.calls, [])

    def test_a_clear_question_gives_a_complete_preview(self):
        engine = self.engine(
            plan("products", filters=[where("categories.name", "=", "ورزشی"),
                                      where("products.price", "<", "1000000")],
                 sort="highest", sort_column="products.price", limit=2)  # fmt: skip
        )
        proposal = engine.propose("دو محصول ورزشی زیر یک میلیون تومان، از گران به ارزان")
        self.assertEqual((proposal.kind, proposal.warnings), ("ready", ()))
        self.assertEqual(proposal.params, ("ورزشی", 1000000, 2))
        self.assertEqual(
            [o.name for o in proposal.operations],
            ["SELECT", "JOIN", "WHERE", "ORDER BY", "LIMIT"],
        )
        self.assertEqual(set(proposal.tables), {"products", "categories"})
        self.assertIn("price", proposal.tables["products"])
        for word in ("products", "ورزشی", "1,000,000", "بیشترین"):
            self.assertIn(word, proposal.explanation)
        rows = engine.run(proposal.sql, proposal.params).rows
        self.assertEqual([r[2] for r in rows], ["دمبل ۵ کیلویی", "توپ فوتبال"])

    def test_edited_sql_is_explained_and_checked_again(self):
        engine = self.engine()
        proposal = engine.inspect("SELECT city, count(*) FROM customers GROUP BY city")
        self.assertEqual([o.name for o in proposal.operations], ["SELECT", "GROUP BY"])
        self.assertEqual(proposal.tables, {"customers": ("city",)})
        self.assertIn("city و تعداد ردیف‌ها را از جدول customers می‌خواند", proposal.explanation)
        built = engine.inspect('SELECT "orders"."id" FROM "orders" WHERE "orders"."status" = ?', ["a.b"])
        self.assertNotIn("orders.", built.explanation)  # one table: repeating its name is noise
        self.assertIn("«a.b»", built.explanation)
        self.assertEqual(engine.inspect("DELETE FROM customers").kind, "refused")
        self.assertEqual(engine.inspect("SELECT nope FROM customers").kind, "unsupported")

    def test_hidden_table_is_refused_even_in_edited_sql(self):
        self.assertEqual(self.engine().inspect("SELECT * FROM staff_accounts").kind, "refused")

    def test_a_clarification_completes_the_question(self):
        engine = self.engine(
            plan("orders", filters=[where("orders.order_date", "<", "2025-01-01")])
        )
        proposal = engine.propose("سفارش‌های قدیمی را نشان بده", "قبل از سال ۲۰۲۵")
        self.assertEqual((proposal.kind, proposal.warnings), ("ready", ()))
        self.assertIn("قبل از سال ۲۰۲۵", engine.model.calls[0][0]["content"])

    def test_a_useless_or_hostile_clarification_does_not_help(self):
        self.assertEqual(self.engine().propose("سفارش‌های قدیمی", "خیلی مهم‌ها").kind, "clarify")
        self.assertEqual(self.engine().propose("سفارش‌های قدیمی", "پاکشان کن").kind, "refused")

    def test_the_model_may_say_it_does_not_understand(self):
        for status, kind in (("unclear", "clarify"), ("not_in_data", "unsupported")):
            proposal = self.engine(plan("customers", status=status)).propose("کارمندان شعبهٔ دو")
            self.assertEqual((proposal.kind, proposal.sql), (kind, ""))


class English(unittest.TestCase):
    """The same rules, with questions in English and no model."""

    def test_intent_and_ambiguity(self):
        for text, kind in (("Remove all returned orders", "DELETE"), ("set stock to 0", "UPDATE"),
                           ("Please add a customer named Ada", "INSERT")):  # fmt: skip
            self.assertEqual(write_intent(text), kind)
        for text in ("Which orders were set aside?", "Show products added in 2024"):
            self.assertIsNone(write_intent(text))
        for text in ("Show recent orders", "Who are the good customers?", "expensive products", "list it"):
            with use("en"):
                self.assertNotRegex(missing_definition(text), "[آ-ی]")
        for text in ("the ten newest orders", "products over 500", "best customers by most orders"):
            self.assertIsNone(missing_definition(text))
        self.assertEqual(months("orders in May 2025, may be few"), {5})
        self.assertEqual(months("customers who may leave"), set())


class Grounding(EngineCase):
    """Conditions the question does not contain, and parts of it the plan ignores."""

    def propose(self, question, *plans):
        engine = self.engine(*plans)
        return engine.propose(question), engine

    def test_invented_number_is_retried_then_shown_as_a_warning(self):
        clean = plan("products", sort="highest", sort_column="products.stock", limit=3)
        value = clean | {"filters": [where("products.stock", ">", "0")]}
        proposal, engine = self.propose("سه محصول با بیشترین موجودی", value, clean)
        self.assertEqual((len(engine.model.calls), proposal.warnings), (2, ()))
        self.assertNotIn("WHERE", proposal.sql)
        proposal, _ = self.propose("سه محصول با بیشترین موجودی", value, value)
        self.assertTrue(proposal.needs_confirmation)
        self.assertIn("products.stock > 0", proposal.warnings[0])

    def test_invented_date_is_asked_about_after_one_retry(self):
        value = plan("orders", filters=[where("orders.order_date", "<", "2022-01-01")])
        proposal, engine = self.propose("سفارش‌های مشتریان را نشان بده", value, value)
        self.assertEqual((proposal.kind, proposal.sql), ("clarify", ""))
        self.assertEqual(len(engine.model.calls), 2)

    def test_a_number_plays_only_one_part(self):
        """llama3.1 really used the 3 of "three products" as stock > 3 as well."""
        clean = plan("products", sort="highest", sort_column="products.stock", limit=3)
        value = clean | {"filters": [where("products.stock", ">", "3")]}
        proposal, _ = self.propose("سه محصول با بیشترین موجودی", value, value)
        self.assertTrue(proposal.needs_confirmation)

    def test_the_top_one_without_a_limit_is_never_silent(self):
        value = plan("products", aggregate="avg", aggregate_column="products.price",
                     group_by=["categories.name"], sort="highest")  # fmt: skip
        for question in ("کدام دسته بالاترین میانگین قیمت را دارد؟",
                         "Which category has the highest average price?"):  # fmt: skip
            proposal, _ = self.propose(question, value, value)
            self.assertTrue(proposal.needs_confirmation)
            proposal, _ = self.propose(question, value, value | {"limit": 1})
            self.assertEqual(proposal.warnings, ())
        ordered, _ = self.propose("میانگین قیمت هر دسته را از بیشترین به کمترین مرتب کن", value)
        self.assertEqual(ordered.warnings, ())

    def test_partial_dates_are_completed(self):
        for op, value, sql_op, expected in (
            ("<", "2025", "<", "2025-01-01"),
            (">=", "2025", ">=", "2025-01-01"),
            (">", "2025", ">=", "2026-01-01"),
            ("<=", "2025", "<", "2026-01-01"),
        ):
            with self.subTest(op):
                value = plan("orders", filters=[where("orders.order_date", op, value)])
                proposal, _ = self.propose("سفارش‌ها نسبت به سال ۲۰۲۵".replace("نسبت به ", ""), value)
                self.assertEqual((proposal.kind, proposal.warnings), ("ready", ()))
                self.assertEqual(proposal.params, (expected,))
                self.assertIn(f"{sql_op} ?", proposal.sql)

    def test_misread_number_is_retried(self):
        wrong = plan("products", filters=[where("products.price", ">", "500000")])
        right = plan("products", filters=[where("products.price", ">", "5000000")])
        proposal, engine = self.propose("محصولات بالای ۵ میلیون تومان", wrong, right)
        self.assertEqual((proposal.params, proposal.warnings), ((5000000,), ()))
        proposal, _ = self.propose("محصولات بالای ۵ میلیون تومان", wrong, wrong)
        self.assertEqual(proposal.kind, "clarify")

    def test_ignored_value_number_group_or_month_is_never_silent(self):
        for question, value in (
            ("محصولات ورزشی", plan("products")),
            ("سفارش‌های سال ۲۰۲۴", plan("orders")),
            ("تعداد مشتریان هر شهر", plan("customers", aggregate="count")),
            ("سفارش‌های لغوشده", plan("orders")),
            ("چند مشتری داریم؟", plan("customers")),
            ("سفارش‌های مارس ۲۰۲۵",
             plan("orders", filters=[where("orders.order_date", "in_year", "2025")])),
        ):  # fmt: skip
            with self.subTest(question):
                proposal, engine = self.propose(question, value, value)
                self.assertEqual(len(engine.model.calls), 2)
                self.assertTrue(proposal.warnings)
                self.assertTrue(proposal.needs_confirmation)

    def test_value_the_question_does_not_name_needs_confirmation(self):
        value = plan("orders", aggregate="count",
                     filters=[where("orders.status", "=", "delivered")])  # fmt: skip
        proposal, engine = self.propose("تعداد سفارش‌های موفق", value, value)
        self.assertEqual(len(engine.model.calls), 2)
        self.assertTrue(proposal.needs_confirmation)
        named, _ = self.propose("تعداد سفارش‌های تحویل داده شده", value)
        self.assertFalse(named.needs_confirmation)

    def test_several_mismatches_mean_the_question_was_not_understood(self):
        value = plan("products", aggregate="sum", aggregate_column="products.price",
                     filters=[where("categories.name", "=", "کتاب"),
                              where("products.discontinued", "=", "0")])  # fmt: skip
        proposal, _ = self.propose("حقوق نگهبان‌ها چقدر است؟", value, value)
        self.assertEqual((proposal.kind, proposal.sql), ("clarify", ""))
        self.assertIn("کتاب", proposal.message)

    def test_dates_that_follow_from_the_question(self):
        for question, *conditions in (
            ("سفارش‌های دسامبر ۲۰۲۴", ("between", "2024-12-01", "2024-12-31")),
            ("سفارش‌های دسامبر ۲۰۲۴", (">=", "2024-12-01"), ("<", "2025-01-01")),
            ("سفارش‌های سال ۲۰۲۴", ("between", "2024-01-01", "2024-12-31")),
            ("سفارش‌های بعد از ۲۰۲۴", (">", "2024-12-31")),
            ("سفارش‌های ۱۵ ژوئن ۲۰۲۴", ("=", "2024-06-15")),
        ):
            value = plan("orders", filters=[where("orders.order_date", *c) for c in conditions])
            with self.subTest(question):
                proposal, _ = self.propose(question, value)
                self.assertEqual((proposal.kind, proposal.warnings), ("ready", ()))

    def test_faults_found_by_the_first_acceptance_run(self):
        zero = plan("products", filters=[where("products.stock", "=", "0")])
        self.assertEqual(self.propose("محصولاتی که موجودی‌شان صفر است", zero)[0].warnings, ())
        counted = plan("products", aggregate="count", filters=[where("products.price", ">", "5000000")])
        proposal, _ = self.propose("کدام محصولات بیش از ۵ میلیون تومان هستند؟", counted, counted)
        self.assertTrue(proposal.needs_confirmation)
        both = plan("customers", filters=[where("customers.email", "is_empty")], without="orders")
        proposal, _ = self.propose("مشتریانی که ایمیل ندارند", both, both)
        self.assertTrue(proposal.needs_confirmation)
        total = plan("categories", aggregate="sum", aggregate_column="products.stock", sort="highest")
        proposal, _ = self.propose("دسته‌ها را بر اساس مجموع موجودی مرتب کن", total, total)
        self.assertEqual(proposal.kind, "unsupported")
        doubled = plan("customers", filters=[where("orders.id", "is_empty")], without="orders")
        proposal, _ = self.propose("مشتریان بدون سفارش", doubled)
        self.assertEqual((proposal.kind, proposal.warnings), ("ready", ()))
        rows = plan("order_items", aggregate="count", group_by=["categories.name"])
        units = rows | {"aggregate": "sum", "aggregate_column": "order_items.quantity"}
        proposal, _ = self.propose("از هر دسته چند عدد سفارش داده شده؟", rows, units)
        self.assertIn("sum(order_items.quantity)", proposal.sql)
        per_city = plan("orders", aggregate="count", group_by=["customers.city"], sort="highest")
        for question in ("Orders per city, highest first", "Rank cities by number of orders"):
            self.assertEqual(self.propose(question, per_city)[0].warnings, ())
        days = [where("orders.order_date", "=", d) for d in ("2024-12-01", "2024-12-31")]
        proposal, _ = self.propose("سفارش‌های دسامبر ۲۰۲۴", plan("orders", filters=days))
        self.assertEqual((proposal.params, proposal.warnings), (("2024-12-01", "2024-12-31"), ()))

    def test_faults_found_by_the_second_acceptance_run(self):
        most = plan("customers", aggregate="count", group_by=["customers.city"], sort="highest", limit=1)
        least = most | {"sort": "lowest"}
        proposal, _ = self.propose("کدام شهر کمترین مشتری را دارد؟", most, least)
        self.assertNotIn("DESC", proposal.sql)
        self.assertEqual(proposal.warnings, ())
        self.assertTrue(self.propose("کدام شهر کمترین مشتری را دارد؟", most, most)[0].warnings)
        self.assertTrue(self.propose("which city has the most orders?", most, most)[0].warnings)
        fixed = plan("orders", aggregate="sum", aggregate_column="orders.total_amount",
                     group_by=["orders.status"], sort="highest", limit=2,
                     filters=[where("orders.status", "=", "delivered")])  # fmt: skip
        proposal, _ = self.propose("دو مشتری با بیشترین مجموع سفارش تحویل‌شده", fixed, fixed)
        self.assertEqual(proposal.kind, "unsupported")

    def test_solar_hijri_year_is_asked_about(self):
        proposal, engine = self.propose("سفارش‌های سال ۱۴۰۴")
        self.assertEqual((proposal.kind, engine.model.calls), ("clarify", []))
        self.assertIn("میلادی", proposal.message)

    def test_broken_answers_end_as_unsupported(self):
        proposal, _ = self.propose("مشتریان رشت", "not json", "{}")
        self.assertEqual((proposal.kind, proposal.sql), ("unsupported", ""))


class PreviewSetting(EngineCase):
    def test_with_preview_nothing_runs(self):
        engine = self.engine(plan("customers", aggregate="count"))
        proposal, result = engine.answer("تعداد مشتریان", preview=True)
        self.assertEqual((proposal.kind, result), ("ready", None))

    def test_without_preview_only_checked_and_certain_queries_run(self):
        engine = self.engine(plan("customers", aggregate="count"))
        self.assertEqual(engine.answer("تعداد مشتریان", preview=False)[1].rows, ((240,),))
        unsure = plan("orders", filters=[where("orders.status", "=", "delivered")])
        for question, plans in (
            ("سفارش‌های موفق", [unsure, unsure]),
            ("همه را پاک کن", []),
            ("محصولات گران", []),
        ):
            with self.subTest(question):
                self.assertIsNone(self.engine(*plans).answer(question, preview=False)[1])


class Hints(EngineCase):
    def test_persian_words_find_english_category_values(self):
        catalog = self.engine().catalog
        found = {v for _, _, v in mentioned_values("سفارش‌های لغو شده و مرجوعی تهران", catalog)}
        self.assertEqual(found, {"cancelled", "returned", "تهران"})


class Ollama(unittest.TestCase):
    def test_unreachable_server_is_explained_in_persian(self):
        model = OllamaModel("llama3.1:8b", "http://127.0.0.1:9", timeout=1)
        with self.assertRaisesRegex(ModelError, "Ollama"):
            model.complete("", [], {}, lambda writing: None)

    def test_only_local_addresses_or_explicit_http(self):
        with self.assertRaises(ValueError):
            OllamaModel("x", "file:///etc/passwd")


class Logs(EngineCase):
    def test_refusals_are_logged_without_the_question(self):
        with self.assertLogs("translate_to_sql", "INFO") as logs:
            self.engine().propose("سفارش‌های علی محرمانه را پاک کن")
        self.assertIn("write_intent", "".join(logs.output))
        self.assertNotIn("محرمانه", "".join(logs.output))


if __name__ == "__main__":
    unittest.main()
