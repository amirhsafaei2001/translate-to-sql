import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from acceptance.grading import matches
from acceptance.tuning import TUNING
from sample.build import build
from translate_to_sql.database.catalog import read_catalog
from translate_to_sql.database.schema import read_schema
from translate_to_sql.language.explain import explain
from translate_to_sql.language.plan import PlanError, build_sql, plan_schema, tidy_plan
from translate_to_sql.language.text import mentioned_values
from translate_to_sql.security import AccessPolicy, SQLiteGate


def plan(table, **changes):
    empty = dict(aggregate="none", aggregate_column="*", group_by=[], filters=[], without="none",
                 sort="none", sort_column="aggregate", limit=0)  # fmt: skip
    return {"table": table} | empty | changes


def where(column, op, *values):
    return {"column": column, "op": op, "values": list(values)}


CORRECT = {
    "T1": plan("customers", filters=[where("customers.city", "=", "رشت")]),
    "T2": plan("products", filters=[where("categories.name", "=", "ورزشی"),
                                    where("products.price", "<", "۱٬۰۰۰٬۰۰۰")]),
    "T3": plan("orders", aggregate="count", filters=[where("orders.status", "=", "returned")]),
    "T4": plan("customers", aggregate="count", group_by=["customers.city"]),
    "T5": plan("customers", aggregate="sum", aggregate_column="orders.total_amount",
               group_by=["customers.city"], filters=[where("orders.order_date", "in_year", "2024")]),
    "T6": plan("products", sort="highest", sort_column="products.stock", limit=3),
    "T7": plan("categories", aggregate="avg", aggregate_column="products.price",
               group_by=["categories.name"], sort="highest", limit=1),
    "T8": plan("orders", aggregate="avg", aggregate_column="orders.total_amount",
               group_by=["orders.status"],
               filters=[where("orders.status", "=", "delivered", "cancelled")]),
}  # fmt: skip


class Plans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        path = build(Path(folder.name) / "shop.db")
        schema = read_schema(path)
        cls.gate = SQLiteGate(path, AccessPolicy.from_schema(schema))
        cls.catalog = read_catalog(schema, cls.gate)

    def rows(self, value):
        return list(self.gate.run(*build_sql(value, self.catalog)).rows)

    def test_a_correct_plan_exists_for_every_tuning_question(self):
        for question in TUNING:
            with self.subTest(question.id):
                expected = list(self.gate.run(question.reference).rows)
                self.assertTrue(matches(question, expected, self.rows(CORRECT[question.id])))

    def test_values_are_bound_never_written_into_the_sql(self):
        text = "'; DROP TABLE customers; --"
        sql, params = build_sql(
            plan("customers", filters=[where("customers.city", "=", text)]), self.catalog
        )
        self.assertNotIn("DROP", sql)
        self.assertEqual(params, [text])

    def test_counting_across_a_one_to_many_link_counts_each_row_once(self):
        value = plan("customers", aggregate="count", filters=[where("orders.status", "=", "delivered")])
        direct = "SELECT count(DISTINCT customer_id) FROM orders WHERE status = 'delivered'"
        self.assertEqual(self.rows(value), list(self.gate.run(direct).rows))

    def test_a_sum_that_would_repeat_rows_is_refused(self):
        value = plan("orders", aggregate="sum", aggregate_column="orders.total_amount",
                     group_by=["categories.name"])  # fmt: skip
        with self.assertRaises(PlanError):
            build_sql(value, self.catalog)

    def test_groups_that_hold_one_row_each_are_refused(self):
        for group in ("customers.id", "orders.customer_id", "customers.full_name"):
            value = plan("customers", aggregate="count", group_by=[group], sort="highest")
            with self.subTest(group), self.assertRaisesRegex(PlanError, "whose rows are counted"):
                build_sql(value, self.catalog)

    def test_a_join_written_as_a_filter_is_ignored(self):
        """llama3.1 really writes these; the code already makes the join."""
        clean = [where("categories.name", "=", "ورزشی")]
        for extra in (where("products.category_id", "=", "categories.id"),
                      where("products.id", "=", "products.id")):  # fmt: skip
            value = plan("products", filters=[*clean, extra])
            tidied = tidy_plan(value, self.catalog)
            self.assertEqual(tidied, plan("products", filters=clean))
        kept = plan("products", filters=[where("products.id", "=", "categories.id")])
        with self.assertRaises(PlanError):
            build_sql(tidy_plan(kept, self.catalog), self.catalog)

    def test_contradictions_are_refused(self):
        for value in (
            plan("orders", filters=[where("orders.status", "=", "shipped"),
                                    where("orders.status", "=", "pending")]),
            plan("customers", without="orders",
                 filters=[where("orders.status", "=", "shipped")]),
        ):  # fmt: skip
            with self.subTest(value), self.assertRaisesRegex(PlanError, "contradict"):
                build_sql(value, self.catalog)

    def test_grouping_by_a_key_also_shows_the_name(self):
        value = plan("orders", aggregate="count", group_by=["orders.customer_id"],
                     sort="highest", limit=1)  # fmt: skip
        direct = """SELECT c.id, c.full_name, count(*) FROM orders o JOIN customers c
            ON c.id = o.customer_id GROUP BY c.id ORDER BY 3 DESC LIMIT 1"""
        self.assertEqual(self.rows(value), list(self.gate.run(direct).rows))

    def test_times_of_day_do_not_fall_out_of_a_range(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "t.db"
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(
                """CREATE TABLE visits (at TEXT);
                INSERT INTO visits VALUES ('2025-03-31 18:30:00'), ('2025-04-01 00:00:00');"""
            )
        schema = read_schema(path)
        gate = SQLiteGate(path, AccessPolicy.from_schema(schema))
        value = plan("visits", aggregate="count",
                     filters=[where("visits.at", "between", "2025-03-01", "2025-03-31")])  # fmt: skip
        self.assertEqual(gate.run(*build_sql(value, read_catalog(schema, gate))).rows, ((1,),))

    def test_the_sql_is_easy_to_read(self):
        simple = plan("customers", aggregate="count", group_by=["customers.city"],
                      filters=[where("customers.city", "=", "رشت")])  # fmt: skip
        self.assertEqual(
            build_sql(simple, self.catalog)[0],
            "SELECT city, count(*) FROM customers WHERE city = ? GROUP BY city",
        )
        joined, _ = build_sql(CORRECT["T7"], self.catalog)
        self.assertIn("FROM products JOIN categories ON products.category_id = categories.id", joined)

    def test_reserved_and_unusual_names_are_quoted(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "k.db"
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(
                """CREATE TABLE "order" ("group" TEXT, "a b" TEXT, "x;--" TEXT, "1st" TEXT);
                INSERT INTO "order" VALUES ('g', 'b', 'x', '1');"""
            )
        schema = read_schema(path)
        gate = SQLiteGate(path, AccessPolicy.from_schema(schema))
        catalog = read_catalog(schema, gate)
        value = plan("order", filters=[where("order.group", "=", "g")])
        sql, params = build_sql(value, catalog)
        self.assertIn('"group", "a b", "x;--", "1st" FROM "order"', sql)
        self.assertEqual(gate.run(sql, params).rows, (("g", "b", "x", "1"),))

    def test_an_empty_text_means_no_value(self):
        empty = [{"column": "customers.email", "op": "=", "values": [""]},
                 {"column": "customers.email", "op": "is_empty", "values": ["true"]}]  # fmt: skip
        plan = {"table": "customers", "aggregate": "none", "aggregate_column": "*", "group_by": [], "filters": empty,
                "without": "none", "sort": "none", "sort_column": "aggregate", "limit": 0}  # fmt: skip
        sql, params = build_sql(tidy_plan(plan, self.catalog), self.catalog)
        self.assertNotIn("= ?", sql)
        self.assertEqual((sql.count("email IS NULL") > 0, params), (True, []))

    def test_explanations_show_any_value_as_it_is(self):
        for dialect in ("sqlite", "postgres", "mysql"):
            for value in ("x'\\", "\\'", "a\\b"):
                with self.subTest(dialect, value=value):
                    text = explain("SELECT id FROM t WHERE a = ?", (value,), dialect)[1]
                    self.assertIn(f"«{value}»", text)

    def test_a_view_over_a_closed_table_is_left_out(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "v.db"
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(
                """CREATE TABLE users (name TEXT, password TEXT); CREATE TABLE items (kind DATE);
                INSERT INTO items VALUES ('2025-01-02');
                CREATE VIEW leak AS SELECT password AS word FROM users;
                CREATE VIEW kinds AS SELECT kind FROM items;"""
            )
        schema = read_schema(path)
        catalog = read_catalog(schema, SQLiteGate(path, AccessPolicy.from_schema(schema)))
        self.assertEqual(set(catalog.tables), {"items", "kinds"})
        self.assertIn(("items", "kind"), catalog.dates)  # declared DATE, stored as text

    def test_missing_related_rows_and_months(self):
        idle = self.rows(plan("customers", without="orders"))
        direct = "SELECT count(*) FROM customers WHERE id NOT IN (SELECT customer_id FROM orders)"
        self.assertEqual(len(idle), self.gate.run(direct).rows[0][0])
        months = plan("orders", aggregate="count", group_by=["orders.order_date by month"])
        self.assertEqual(len(self.rows(months)), 24)

    def test_malformed_plans_are_errors(self):
        for value in (
            {},
            plan("staff_accounts"),
            plan("customers", filters=[where("customers.nope", "=", "x")]),
            plan("customers", filters=[where("customers.city", "=")]),
            plan("customers", filters=[where("customers.city", "; DROP", "x")]),
            plan("products", filters=[where("products.price", ">", "گران")]),
            plan("customers", limit=-1),
            plan("customers", limit="5; DROP"),
            plan("customers", group_by=["customers.city"]),
            plan("customers", sort="highest"),
        ):
            with self.subTest(value), self.assertRaises(PlanError):
                build_sql(value, self.catalog)

    def test_known_values_are_found_in_the_question(self):
        def found(text):
            return {value for _, _, value in mentioned_values(text, self.catalog)}

        self.assertEqual(found("محصولات ورزشی در تهران"), {"ورزشی", "تهران"})
        self.assertEqual(found("اسباب بازي‌ها كدام‌اند"), {"اسباب‌بازی"})
        self.assertEqual(found("لوازم‌خانگی"), {"لوازم خانگی"})
        self.assertEqual(found("همهٔ یزدی‌ها"), set())

    def test_conditions_are_limited_by_kind_of_column(self):
        kinds = plan_schema(self.catalog)["properties"]["filters"]["items"]["anyOf"]
        status = next(k["properties"] for k in kinds
                      if "orders.status" in k["properties"]["column"]["enum"])  # fmt: skip
        self.assertNotIn("in_year", status["op"]["enum"])
        self.assertIn("cancelled", status["values"]["items"]["enum"])

    def test_hidden_tables_never_reach_the_model(self):
        self.assertNotIn("staff_accounts", self.catalog.describe() + str(plan_schema(self.catalog)))
        self.assertIn("تهران", self.catalog.describe())

    def test_file_unchanged_and_names_with_spaces_work(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "x.db"
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(
                '''CREATE TABLE "سفارش ها" ("مبلغ کل" INTEGER, "وضع ""x""" TEXT);
                INSERT INTO "سفارش ها" VALUES (5, 'a'), (7, 'b');'''
            )
        schema = read_schema(path)
        gate = SQLiteGate(path, AccessPolicy.from_schema(schema))
        catalog = read_catalog(schema, gate)
        value = plan("سفارش ها", aggregate="sum", aggregate_column="سفارش ها.مبلغ کل",
                     filters=[where('سفارش ها.وضع "x"', "=", "b")])  # fmt: skip
        self.assertEqual(gate.run(*build_sql(value, catalog)).rows, ((7,),))


if __name__ == "__main__":
    unittest.main()
