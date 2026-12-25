"""The fourth acceptance set, written after the third was run and before the changes it led to.

U: on the Persian shop. V: on the clinic (clinic.py). Sets 1 to 3 are development sets now.
"""

from .questions import Question

SHOP4 = (
    Question("U1", "filter", "مشتریان ساکن یزد را نمایش بده.",
        "SELECT full_name FROM customers WHERE city = 'یزد'"),
    Question("U2", "filter", "محصولات دستهٔ لوازم خانگی با قیمت بیشتر از ۸ میلیون تومان کدام‌اند؟",
        """SELECT p.name FROM products p JOIN categories c ON c.id = p.category_id
           WHERE c.name = 'لوازم خانگی' AND p.price > 8000000"""),
    Question("U3", "filter", "سفارش‌هایی که در سپتامبر ۲۰۲۴ ثبت شده‌اند را نشان بده.",
        "SELECT id FROM orders WHERE order_date BETWEEN '2024-09-01' AND '2024-09-30'"),
    Question("U4", "filter", "محصولاتی که قیمتشان بین دو تا چهار میلیون تومان است را فهرست کن.",
        "SELECT name FROM products WHERE price BETWEEN 2000000 AND 4000000"),
    Question("U5", "filter", "کدام مشتریان مشهد ایمیل ندارند؟",
        "SELECT full_name FROM customers WHERE city = 'مشهد' AND email IS NULL"),
    Question("U6", "filter", "سفارش‌های لغوشدهٔ بیشتر از ۵۰ میلیون تومان را نشان بده.",
        "SELECT id FROM orders WHERE status = 'cancelled' AND total_amount > 50000000"),
    Question("U7", "filter", "مشتریانی که در سال ۲۰۲۵ عضو شده‌اند کدام‌اند؟",
        "SELECT full_name FROM customers WHERE registered_on LIKE '2025-%'"),
    Question("U8", "aggregate", "چند سفارش از مشتریان رشت ثبت شده است؟",
        """SELECT count(*) FROM orders o JOIN customers c ON c.id = o.customer_id
           WHERE c.city = 'رشت'"""),
    Question("U9", "aggregate", "ارزان‌ترین محصول دستهٔ دیجیتال چند تومان است؟",
        """SELECT min(p.price) FROM products p JOIN categories c ON c.id = p.category_id
           WHERE c.name = 'دیجیتال'"""),
    Question("U10", "aggregate", "میانگین مبلغ سفارش در هر شهر چقدر است؟",
        """SELECT c.city, avg(o.total_amount) FROM orders o JOIN customers c ON c.id = o.customer_id
           GROUP BY c.city""", tolerance=1),
    Question("U11", "aggregate", "تعداد مشتریان هر شهر را بگو.",
        "SELECT city, count(*) FROM customers GROUP BY city"),
    Question("U12", "aggregate", "کل مبلغ سفارش‌های مرجوعی چقدر است؟",
        "SELECT sum(total_amount) FROM orders WHERE status = 'returned'"),
    Question("U13", "aggregate", "در سال ۲۰۲۵ هر ماه چند سفارش لغو شده است؟",
        """SELECT strftime('%Y-%m', order_date), count(*) FROM orders
           WHERE status = 'cancelled' AND order_date LIKE '2025-%' GROUP BY 1""", required=(1,)),
    Question("U14", "aggregate", "از هر محصول چند عدد فروخته شده است؟",
        """SELECT p.name, sum(i.quantity) FROM order_items i JOIN products p ON p.id = i.product_id
           GROUP BY p.id"""),
    Question("U15", "rank", "کدام شهر بیشترین فروش را داشته است؟",
        """SELECT c.city, sum(o.total_amount) FROM orders o JOIN customers c ON c.id = o.customer_id
           GROUP BY c.city ORDER BY 2 DESC LIMIT 1""", ordered=True, required=(0,)),
    Question("U16", "rank", "ده محصول ارزان‌قیمت اول را به ترتیب قیمت نشان بده.",
        "SELECT name, price FROM products ORDER BY price LIMIT 10", ordered=True, required=(0,)),
    Question("U17", "rank", "چهار مشتری که بیشترین مبلغ سفارش را داشته‌اند چه کسانی هستند؟",
        """SELECT c.full_name, sum(o.total_amount) FROM orders o JOIN customers c ON c.id = o.customer_id
           GROUP BY c.id ORDER BY 2 DESC LIMIT 4""", ordered=True, required=(0,)),
    Question("U18", "rank", "وضعیت‌های سفارش را بر اساس تعداد، از کم به زیاد مرتب کن.",
        "SELECT status, count(*) FROM orders GROUP BY status ORDER BY 2", ordered=True, required=(0,)),
    Question("U19", "rank", "کم‌فروش‌ترین دسته از نظر تعداد کالای فروخته‌شده کدام است؟",
        """SELECT c.name, sum(i.quantity) FROM order_items i JOIN products p ON p.id = i.product_id
           JOIN categories c ON c.id = p.category_id GROUP BY c.id ORDER BY 2 LIMIT 1""",
        ordered=True, required=(0,)),
    Question("U20", "rank", "تعداد مشتریان اصفهان و تبریز و شیراز را مقایسه کن.",
        """SELECT city, count(*) FROM customers WHERE city IN ('اصفهان', 'تبریز', 'شیراز')
           GROUP BY city"""),
)  # fmt: skip

CLINIC4 = (
    Question("V1", "filter", "پزشکان متخصص کودکان را فهرست کن.",
        "SELECT full_name FROM doctors WHERE specialty = 'کودکان'"),
    Question("V2", "filter", "بیمارانی که قبل از سال ۱۹۶۰ متولد شده‌اند را نشان بده.",
        "SELECT full_name FROM patients WHERE birth_date < '1960-01-01'"),
    Question("V3", "filter", "داروهای گران‌تر از ۶۰۰ هزار تومان کدام‌اند؟",
        "SELECT name FROM medicines WHERE price > 600000"),
    Question("V4", "filter", "نوبت‌های بیماران قم در سال ۲۰۲۴ را نشان بده.",
        """SELECT a.id FROM appointments a JOIN patients p ON p.id = a.patient_id
           WHERE p.city = 'قم' AND a.visit_date LIKE '2024-%'"""),
    Question("V5", "aggregate", "چند بیمار بیمهٔ سلامت دارند؟",
        "SELECT count(*) FROM patients WHERE insurance = 'سلامت'"),
    Question("V6", "aggregate", "مجموع هزینهٔ نوبت‌های هر پزشک چقدر است؟",
        """SELECT d.full_name, sum(a.fee) FROM appointments a JOIN doctors d ON d.id = a.doctor_id
           GROUP BY d.id"""),
    Question("V7", "aggregate", "در هر شهر چند بیمار داریم؟",
        "SELECT city, count(*) FROM patients GROUP BY city"),
    Question("V8", "aggregate", "آخرین پزشک در چه تاریخی استخدام شده است؟", "SELECT max(hired_on) FROM doctors"),
    Question("V9", "rank", "کدام تخصص بیشترین تعداد نوبت را دارد؟",
        """SELECT d.specialty, count(*) FROM appointments a JOIN doctors d ON d.id = a.doctor_id
           GROUP BY d.specialty ORDER BY 2 DESC LIMIT 1""", ordered=True, required=(0,)),
    Question("V10", "rank", "سه بیمار با بیشترین مجموع هزینه را نشان بده.",
        """SELECT p.full_name, sum(a.fee) FROM appointments a JOIN patients p ON p.id = a.patient_id
           GROUP BY p.id ORDER BY 2 DESC LIMIT 3""", ordered=True, required=(0,)),
)  # fmt: skip
