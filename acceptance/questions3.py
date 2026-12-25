"""The third acceptance set, written before the word links that it is meant to test.

P: on the Persian shop. Q: on a clinic (clinic.py), a database nothing was tuned on.
Sets 1 and 2 helped to find faults, so they are development sets now.
"""

from .questions import Question

SHOP = (
    Question("P1", "filter", "مشتریان اهل رشت را لیست کن.",
        "SELECT full_name FROM customers WHERE city = 'رشت'"),
    Question("P2", "filter", "محصولاتی که قیمتشان بالای ۱۰ میلیون تومان است را نشان بده.",
        "SELECT name FROM products WHERE price > 10000000"),
    Question("P3", "filter", "کدام سفارش‌ها در مارس ۲۰۲۵ لغو شده‌اند؟",
        """SELECT id FROM orders WHERE status = 'cancelled'
           AND order_date BETWEEN '2025-03-01' AND '2025-03-31'"""),
    Question("P4", "filter", "کدام محصولات صنایع دستی قیمتشان بین یک تا سه میلیون تومان است؟",
        """SELECT p.name FROM products p JOIN categories c ON c.id = p.category_id
           WHERE c.name = 'صنایع دستی' AND p.price BETWEEN 1000000 AND 3000000"""),
    Question("P5", "filter", "مشتری‌هایی که بعد از سال ۲۰۲۴ ثبت‌نام کرده‌اند چه کسانی هستند؟",
        "SELECT full_name FROM customers WHERE registered_on >= '2025-01-01'"),
    Question("P6", "filter", "کدام مشتریان تهران تا حالا سفارشی نداده‌اند؟",
        """SELECT full_name FROM customers WHERE city = 'تهران'
           AND id NOT IN (SELECT customer_id FROM orders)"""),
    Question("P7", "filter", "سفارش‌های ارسال‌شدهٔ مشتریان اصفهان را نشان بده.",
        """SELECT o.id FROM orders o JOIN customers c ON c.id = o.customer_id
           WHERE o.status = 'shipped' AND c.city = 'اصفهان'"""),
    Question("P8", "aggregate", "در سال ۲۰۲۴ چند سفارش داشته‌ایم؟",
        "SELECT count(*) FROM orders WHERE order_date LIKE '2024-%'"),
    Question("P9", "aggregate", "گران‌ترین محصول چه قیمتی دارد؟", "SELECT max(price) FROM products"),
    Question("P10", "aggregate", "جمع فروش هر ماه سال ۲۰۲۴ چقدر بوده؟",
        """SELECT strftime('%Y-%m', order_date), sum(total_amount) FROM orders
           WHERE order_date LIKE '2024-%' GROUP BY 1""", required=(1,)),
    Question("P11", "aggregate", "میانگین موجودی انبار محصولات هر دسته چقدر است؟",
        """SELECT c.name, avg(p.stock) FROM products p JOIN categories c ON c.id = p.category_id
           GROUP BY c.id""", tolerance=0.01),
    Question("P12", "aggregate", "چند مشتری تهرانی ایمیل ندارند؟",
        "SELECT count(*) FROM customers WHERE city = 'تهران' AND email IS NULL"),
    Question("P13", "aggregate", "در هر سال مجموع مبلغ سفارش‌ها چقدر بوده است؟",
        "SELECT strftime('%Y', order_date), sum(total_amount) FROM orders GROUP BY 1"),
    Question("P14", "aggregate", "از محصولات دستهٔ کتاب مجموعاً چند عدد فروخته شده است؟",
        """SELECT sum(i.quantity) FROM order_items i JOIN products p ON p.id = i.product_id
           JOIN categories c ON c.id = p.category_id WHERE c.name = 'کتاب'"""),
    Question("P15", "rank", "پرفروش‌ترین محصول از نظر تعداد کدام است؟",
        """SELECT p.name, sum(i.quantity) FROM order_items i JOIN products p ON p.id = i.product_id
           GROUP BY p.id ORDER BY 2 DESC LIMIT 1""", ordered=True, required=(0,)),
    Question("P16", "rank", "سه شهری که بیشترین مبلغ سفارش را داشته‌اند نام ببر.",
        """SELECT c.city, sum(o.total_amount) FROM orders o JOIN customers c ON c.id = o.customer_id
           GROUP BY c.city ORDER BY 2 DESC LIMIT 3""", ordered=True, required=(0,)),
    Question("P17", "rank", "کدام مشتری بیشترین تعداد سفارش را ثبت کرده است؟",
        """SELECT c.full_name, count(*) FROM orders o JOIN customers c ON c.id = o.customer_id
           GROUP BY c.id ORDER BY 2 DESC LIMIT 1""", ordered=True, required=(0,)),
    Question("P18", "aggregate", "آخرین سفارش در چه تاریخی ثبت شده است؟",
        "SELECT max(order_date) FROM orders"),
    Question("P19", "rank", "دسته‌ها را بر اساس میانگین قیمت از کم به زیاد مرتب کن.",
        """SELECT c.name, avg(p.price) FROM products p JOIN categories c ON c.id = p.category_id
           GROUP BY c.id ORDER BY 2""", ordered=True, required=(0,)),
    Question("P20", "rank", "مجموع مبلغ سفارش‌های تبریز و یزد را مقایسه کن.",
        """SELECT c.city, sum(o.total_amount) FROM orders o JOIN customers c ON c.id = o.customer_id
           WHERE c.city IN ('تبریز', 'یزد') GROUP BY c.city"""),
)  # fmt: skip

CLINIC = (
    Question("Q1", "filter", "بیماران اهل مشهد را نشان بده.",
        "SELECT full_name FROM patients WHERE city = 'مشهد'"),
    Question("Q2", "filter", "نوبت‌های لغوشدهٔ سال ۲۰۲۵ را نشان بده.",
        "SELECT id FROM appointments WHERE status = 'cancelled' AND visit_date LIKE '2025-%'"),
    Question("Q3", "filter", "کدام داروها کمتر از ۵۰ عدد موجودی دارند؟",
        "SELECT name FROM medicines WHERE stock < 50"),
    Question("Q4", "filter", "بیمارانی که بیمه ندارند چه کسانی هستند؟",
        "SELECT full_name FROM patients WHERE insurance IS NULL"),
    Question("Q5", "aggregate", "چند پزشک متخصص قلب داریم؟",
        "SELECT count(*) FROM doctors WHERE specialty = 'قلب'"),
    Question("Q6", "aggregate", "هر پزشک چند نوبت داشته است؟",
        """SELECT d.full_name, count(*) FROM appointments a JOIN doctors d ON d.id = a.doctor_id
           GROUP BY d.id"""),
    Question("Q7", "aggregate", "میانگین هزینهٔ ویزیت به تفکیک تخصص چقدر است؟",
        """SELECT d.specialty, avg(a.fee) FROM appointments a JOIN doctors d ON d.id = a.doctor_id
           GROUP BY d.specialty""", tolerance=1),
    Question("Q8", "aggregate", "در هر سال چند پزشک استخدام شده‌اند؟",
        "SELECT strftime('%Y', hired_on), count(*) FROM doctors GROUP BY 1"),
    Question("Q9", "rank", "سه شهری که بیشترین بیمار را دارند کدام‌اند؟",
        "SELECT city, count(*) FROM patients GROUP BY city ORDER BY 2 DESC LIMIT 3",
        ordered=True, required=(0,)),
    Question("Q10", "rank", "کدام دارو بیشترین تعداد تجویز را داشته است؟",
        """SELECT m.name, count(*) FROM prescriptions p JOIN medicines m ON m.id = p.medicine_id
           GROUP BY m.id ORDER BY 2 DESC LIMIT 1""", ordered=True, required=(0,)),
)  # fmt: skip
