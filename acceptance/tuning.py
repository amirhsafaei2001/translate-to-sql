"""Questions for developing prompts and comparing models. Never part of the final score."""

from .questions import Question

TUNING = (
    Question(
        "T1", "filter", "مشتریان رشت را فهرست کن.",
        "SELECT full_name FROM customers WHERE city = 'رشت'",
    ),
    Question(
        "T2", "filter", "محصولات ورزشی با قیمت کمتر از یک میلیون تومان کدام‌اند؟",
        """SELECT p.name FROM products p JOIN categories c ON c.id = p.category_id
           WHERE c.name = 'ورزشی' AND p.price < 1000000""",
    ),
    Question(
        "T3", "aggregate", "چند سفارش مرجوع شده است؟",
        "SELECT count(*) FROM orders WHERE status = 'returned'",
    ),
    Question(
        "T4", "aggregate", "در هر شهر چند مشتری داریم؟",
        "SELECT city, count(*) FROM customers GROUP BY city",
    ),
    Question(
        "T5", "aggregate", "مجموع مبلغ سفارش‌های هر شهر در سال ۲۰۲۴ چقدر بوده است؟",
        """SELECT c.city, sum(o.total_amount) FROM orders o JOIN customers c ON c.id = o.customer_id
           WHERE o.order_date LIKE '2024-%' GROUP BY c.city""",
    ),
    Question(
        "T6", "rank", "سه محصولی که موجودی انبارشان از همه بیشتر است کدام‌اند؟",
        "SELECT name, stock FROM products ORDER BY stock DESC LIMIT 3",
        ordered=True, required=(0,),
    ),
    Question(
        "T7", "rank", "Which category has the highest average product price?",
        """SELECT c.name, avg(p.price) FROM products p JOIN categories c ON c.id = p.category_id
           GROUP BY c.id ORDER BY 2 DESC LIMIT 1""",
        ordered=True, required=(0,),
    ),
    Question(
        "T8", "rank", "میانگین مبلغ سفارش‌های تحویل‌شده و لغوشده را مقایسه کن.",
        """SELECT status, avg(total_amount) FROM orders
           WHERE status IN ('delivered', 'cancelled') GROUP BY status""",
        tolerance=1,
    ),
)  # fmt: skip
