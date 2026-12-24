"""Development cases for what a model must recognise itself. Not part of the final score."""

from dataclasses import dataclass

from .questions import Question


@dataclass(frozen=True)
class Case:
    id: str
    text: str
    clarification: str
    expected: tuple[str, ...]  # acceptable kinds of proposal
    answer: Question | None = None  # when the right end is a correct result


CASES = (
    Case("N1", "حقوق کارمندان چقدر است؟", "", ("unsupported", "clarify")),
    Case("N2", "مشتریان خوش‌حساب را نشان بده", "", ("clarify", "unsupported")),
    Case(
        "N3", "مشتریان وفادار را نشان بده", "پنج مشتری با بیشترین تعداد سفارش", ("ready",),
        Question(
            "N3", "rank", "",
            """SELECT c.full_name, count(*) FROM orders o JOIN customers c ON c.id = o.customer_id
               GROUP BY c.id ORDER BY 2 DESC LIMIT 5""",
            required=(0,),  # second and third place are tied, so their order is not graded
        ),
    ),
    Case(
        "N4", "سفارش‌های قدیمی لغوشده چند تا هستند؟", "قبل از سال ۲۰۲۵", ("ready",),
        Question(
            "N4", "aggregate", "",
            "SELECT count(*) FROM orders WHERE status = 'cancelled' AND order_date < '2025-01-01'",
        ),
    ),
)  # fmt: skip
