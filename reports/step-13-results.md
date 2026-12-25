# Persian tests of step 13: every question, its SQL and its result

All answers by llama3.1:8b. At most three rows and columns are shown; the comparison used all of them. [Report](step-13.md)

## Second locked test

[Log](step-13-round-2.jsonl)

### U1. مشتریان ساکن یزد را نمایش بده.

- correct
- `SELECT id, full_name, city, email, phone, registered_on FROM customers WHERE city = ?` with `["یزد"]`
- Expected: 19 rows: رضا احمدی; مریم صادقی; زهرا احمدی …
- Result: 19 rows: 30, رضا احمدی, یزد; 47, مریم صادقی, یزد; 52, زهرا احمدی, یزد …

### U2. محصولات دستهٔ لوازم خانگی با قیمت بیشتر از ۸ میلیون تومان کدام‌اند؟

- correct
- `SELECT products.id, products.category_id, products.name, products.price, products.stock, products.discontinued FROM products JOIN categories ON products.category_id = categories.id WHERE categories.name = ? AND products.price > ?` with `["لوازم خانگی", 8000000]`
- Expected: 2 rows: جاروبرقی توفان; یخچال زمهریر
- Result: 2 rows: 11, 3, جاروبرقی توفان; 13, 3, یخچال زمهریر

### U3. سفارش‌هایی که در سپتامبر ۲۰۲۴ ثبت شده‌اند را نشان بده.

- correct
- `SELECT id, customer_id, order_date, status, total_amount FROM orders WHERE order_date BETWEEN ? AND ?` with `["2024-09-01", "2024-09-30"]`
- Expected: 66 rows: 469; 470; 471 …
- Result: 66 rows: 469, 75, 2024-09-01; 470, 83, 2024-09-03; 471, 95, 2024-09-03 …

### U4. محصولاتی که قیمتشان بین دو تا چهار میلیون تومان است را فهرست کن.

- correct
- `SELECT id, category_id, name, price, stock, discontinued FROM products WHERE price BETWEEN ? AND ?` with `[2000000, 4000000]`
- Expected: 7 rows: هدفون آوا; چای‌ساز گلدیس; اتوبخار نسیم …
- Result: 7 rows: 8, 2, هدفون آوا; 12, 3, چای‌ساز گلدیس; 14, 3, اتوبخار نسیم …

### U5. کدام مشتریان مشهد ایمیل ندارند؟

- correct
- `SELECT id, full_name, city, email, phone, registered_on FROM customers WHERE city = ? AND email IS NULL` with `["مشهد"]`
- Expected: 3 rows: محمد شریفی; نگین جعفری; نگین سلطانی
- Result: 3 rows: 158, محمد شریفی, مشهد; 181, نگین جعفری, مشهد; 185, نگین سلطانی, مشهد

### U6. سفارش‌های لغوشدهٔ بیشتر از ۵۰ میلیون تومان را نشان بده.

- correct
- `SELECT id, customer_id, order_date, status, total_amount FROM orders WHERE status = ? AND total_amount > ?` with `["cancelled", 50000000]`
- Expected: 44 rows: 186; 192; 217 …
- Result: 44 rows: 186, 78, 2024-05-05; 192, 185, 2024-05-08; 217, 54, 2024-05-21 …

### U7. مشتریانی که در سال ۲۰۲۵ عضو شده‌اند کدام‌اند؟

- correct
- `SELECT id, full_name, city, email, phone, registered_on FROM customers WHERE strftime('%Y', registered_on) = ?` with `["2025"]`
- Expected: 41 rows: نادر جعفری; علی صادقی; سارا رحیمی …
- Result: 41 rows: 8, نادر جعفری, تهران; 15, علی صادقی, تهران; 18, سارا رحیمی, تهران …

### U8. چند سفارش از مشتریان رشت ثبت شده است؟

- correct
- `SELECT customers.city, count(*) FROM orders JOIN customers ON orders.customer_id = customers.id WHERE customers.city = ? GROUP BY customers.city` with `["رشت"]`
- Expected: 1 rows: 258
- Result: 1 rows: رشت, 258

### U9. ارزان‌ترین محصول دستهٔ دیجیتال چند تومان است؟

- correct
- `SELECT min(products.price) FROM products JOIN categories ON products.category_id = categories.id WHERE categories.name = ?` with `["دیجیتال"]`
- Expected: 1 rows: 3200000
- Result: 1 rows: 3200000

### U10. میانگین مبلغ سفارش در هر شهر چقدر است؟

- correct
- `SELECT customers.city, avg(orders.total_amount) FROM orders JOIN customers ON orders.customer_id = customers.id GROUP BY customers.city`
- Expected: 7 rows: اصفهان, 26591505.52; تبریز, 25705135.14; تهران, 25387571.67 …
- Result: 7 rows: اصفهان, 26591505.52; تبریز, 25705135.14; تهران, 25387571.67 …

### U11. تعداد مشتریان هر شهر را بگو.

- correct
- `SELECT city, count(*) FROM customers GROUP BY city`
- Expected: 7 rows: اصفهان, 39; تبریز, 30; تهران, 62 …
- Result: 7 rows: اصفهان, 39; تبریز, 30; تهران, 62 …

### U12. کل مبلغ سفارش‌های مرجوعی چقدر است؟

- correct
- `SELECT sum(total_amount) FROM orders WHERE status = ?` with `["returned"]`
- Expected: 1 rows: 2518225000
- Result: 1 rows: 2518225000

### U13. در سال ۲۰۲۵ هر ماه چند سفارش لغو شده است؟

- correct
- `SELECT strftime('%Y-%m', order_date), count(*) FROM orders WHERE status = ? AND strftime('%Y', order_date) = ? GROUP BY strftime('%Y-%m', order_date)` with `["cancelled", "2025"]`
- Expected: 12 rows: 2025-01, 7; 2025-02, 9; 2025-03, 15 …
- Result: 12 rows: 2025-01, 7; 2025-02, 9; 2025-03, 15 …

### U14. از هر محصول چند عدد فروخته شده است؟

- correct
- `SELECT products.id, products.name, sum(order_items.quantity) FROM order_items JOIN products ON order_items.product_id = products.id GROUP BY products.id, products.name`
- Expected: 40 rows: شاهنامهٔ فردوسی, 261; دیوان حافظ, 793; بوف کور, 602 …
- Result: 40 rows: 1, شاهنامهٔ فردوسی, 261; 2, دیوان حافظ, 793; 3, بوف کور, 602 …

### U15. کدام شهر بیشترین فروش را داشته است؟

- correct
- `SELECT customers.city, sum(orders.total_amount) FROM orders JOIN customers ON orders.customer_id = customers.id GROUP BY customers.city ORDER BY 2 DESC LIMIT ?` with `[1]`
- Expected: 1 rows: تهران, 15054830000
- Result: 1 rows: تهران, 15054830000

### U16. ده محصول ارزان‌قیمت اول را به ترتیب قیمت نشان بده.

- correct
- `SELECT id, category_id, name, price, stock, discontinued FROM products ORDER BY price ASC LIMIT ?` with `[10]`
- Expected: 10 rows: بوف کور, 185000; چای لاهیجان, 210000; سووشون, 240000 …
- Result: 10 rows: 3, 1, بوف کور; 23, 5, چای لاهیجان; 5, 1, سووشون …

### U17. چهار مشتری که بیشترین مبلغ سفارش را داشته‌اند چه کسانی هستند؟

- **wrong, no warning**
- `SELECT DISTINCT customers.id, customers.full_name, customers.city, customers.email, customers.phone, customers.registered_on FROM customers JOIN orders ON orders.customer_id = customers.id ORDER BY orders.total_amount DESC LIMIT ?` with `[4]`
- Expected: 4 rows: شهاب شریفی, 1047090000; نادر صادقی, 787285000; حمید قاسمی, 778115000 …
- Result: 4 rows: 159, حمید قاسمی, مشهد; 49, کاوه عباسی, اصفهان; 42, رضا کریمی, تهران …

### U18. وضعیت‌های سفارش را بر اساس تعداد، از کم به زیاد مرتب کن.

- correct
- `SELECT status, count(*) FROM orders GROUP BY status ORDER BY 2 ASC`
- Expected: 5 rows: returned, 110; pending, 128; shipped, 185 …
- Result: 5 rows: returned, 110; pending, 128; shipped, 185 …

### U19. کم‌فروش‌ترین دسته از نظر تعداد کالای فروخته‌شده کدام است؟

- correct
- `SELECT categories.id, categories.name, sum(order_items.quantity) FROM order_items JOIN products ON order_items.product_id = products.id JOIN categories ON products.category_id = categories.id GROUP BY categories.id, categories.name ORDER BY 3 ASC LIMIT ?` with `[1]`
- Expected: 1 rows: لوازم خانگی, 742
- Result: 1 rows: 3, لوازم خانگی, 742

### U20. تعداد مشتریان اصفهان و تبریز و شیراز را مقایسه کن.

- correct
- `SELECT city, count(*) FROM customers WHERE city IN (?, ?, ?) GROUP BY city` with `["اصفهان", "تبریز", "شیراز"]`
- Expected: 3 rows: اصفهان, 39; تبریز, 30; شیراز, 23
- Result: 3 rows: اصفهان, 39; تبریز, 30; شیراز, 23

### V1. پزشکان متخصص کودکان را فهرست کن.

- correct
- `SELECT id, full_name, specialty, hired_on FROM doctors WHERE specialty = ?` with `["کودکان"]`
- Expected: 1 rows: علی صادقی
- Result: 1 rows: 14, علی صادقی, کودکان

### V2. بیمارانی که قبل از سال ۱۹۶۰ متولد شده‌اند را نشان بده.

- correct
- `SELECT id, full_name, city, birth_date, insurance FROM patients WHERE birth_date < ?` with `["1960-01-01"]`
- Expected: 19 rows: نرگس صادقی; نرگس احمدی; رضا عباسی …
- Result: 19 rows: 1, نرگس صادقی, کرج; 3, نرگس احمدی, مشهد; 14, رضا عباسی, تهران …

### V3. داروهای گران‌تر از ۶۰۰ هزار تومان کدام‌اند؟

- no answer
- منظورتان از «گران» چه حدی است؟ یک عدد یا رتبه بنویسید؛ مثلاً «بیشتر از ۵ میلیون» یا «ده مورد اول».
- Expected: 7 rows: استامینوفن; آموکسی‌سیلین; سرترالین …
- Result: 

### V4. نوبت‌های بیماران قم در سال ۲۰۲۴ را نشان بده.

- no answer
- این سؤال به یک پرس‌وجوی قابل‌اطمینان تبدیل نشد. آن را ساده‌تر یا دقیق‌تر بنویسید.
- Expected: 27 rows: 15; 23; 27 …
- Result: 

### V5. چند بیمار بیمهٔ سلامت دارند؟

- correct
- `SELECT count(*) FROM patients WHERE insurance = ?` with `["سلامت"]`
- Expected: 1 rows: 22
- Result: 1 rows: 22

### V6. مجموع هزینهٔ نوبت‌های هر پزشک چقدر است؟

- correct
- `SELECT doctors.id, doctors.full_name, sum(appointments.fee) FROM appointments JOIN doctors ON appointments.doctor_id = doctors.id GROUP BY doctors.id, doctors.full_name`
- Expected: 15 rows: کیان صادقی, 20140000; امیر رضایی, 25370000; علی صادقی, 23140000 …
- Result: 15 rows: 1, کیان صادقی, 20140000; 2, امیر رضایی, 25370000; 3, علی صادقی, 23140000 …

### V7. در هر شهر چند بیمار داریم؟

- correct
- `SELECT city, count(*) FROM patients GROUP BY city`
- Expected: 5 rows: اهواز, 12; تهران, 48; قم, 16 …
- Result: 5 rows: اهواز, 12; تهران, 48; قم, 16 …

### V8. آخرین پزشک در چه تاریخی استخدام شده است؟

- correct
- `SELECT max(hired_on) FROM doctors`
- Expected: 1 rows: 2025-10-06
- Result: 1 rows: 2025-10-06

### V9. کدام تخصص بیشترین تعداد نوبت را دارد؟

- correct
- `SELECT doctors.specialty, count(*) FROM appointments JOIN doctors ON appointments.doctor_id = doctors.id GROUP BY doctors.specialty ORDER BY 2 DESC LIMIT ?` with `[1]`
- Expected: 1 rows: پوست, 191
- Result: 1 rows: پوست, 191

### V10. سه بیمار با بیشترین مجموع هزینه را نشان بده.

- correct, with warning
- `SELECT patients.id, patients.full_name, sum(appointments.fee) FROM appointments JOIN patients ON appointments.patient_id = patients.id WHERE appointments.fee IS NOT NULL GROUP BY patients.id, patients.full_name ORDER BY 3 DESC LIMIT ?` with `[3]`
- Expected: 3 rows: امیر صادقی, 7300000; امیر احمدی, 6190000; مهدی رحیمی, 6050000
- Result: 3 rows: 22, امیر صادقی, 7300000; 115, امیر احمدی, 6190000; 35, مهدی رحیمی, 6050000

## First locked test

[Log](step-13-after.jsonl)

### P1. مشتریان اهل رشت را لیست کن.

- correct
- `SELECT id, full_name, city, email, phone, registered_on FROM customers WHERE city = ?` with `["رشت"]`
- Expected: 24 rows: آرش سلطانی; آرش مرادی; پویا اکبری …
- Result: 24 rows: 17, آرش سلطانی, رشت; 24, آرش مرادی, رشت; 29, پویا اکبری, رشت …

### P2. محصولاتی که قیمتشان بالای ۱۰ میلیون تومان است را نشان بده.

- correct
- `SELECT id, category_id, name, price, stock, discontinued FROM products WHERE price > ?` with `[10000000]`
- Expected: 7 rows: لپ‌تاپ البرز; گوشی سپهر; تبلت نگار …
- Result: 7 rows: 6, 2, لپ‌تاپ البرز; 7, 2, گوشی سپهر; 9, 2, تبلت نگار …

### P3. کدام سفارش‌ها در مارس ۲۰۲۵ لغو شده‌اند؟

- correct
- `SELECT id, customer_id, order_date, status, total_amount FROM orders WHERE status = ? AND order_date BETWEEN ? AND ?` with `["cancelled", "2025-03-01", "2025-03-31"]`
- Expected: 15 rows: 1060; 1066; 1075 …
- Result: 15 rows: 1060, 180, 2025-03-04; 1066, 18, 2025-03-05; 1075, 224, 2025-03-07 …

### P4. کدام محصولات صنایع دستی قیمتشان بین یک تا سه میلیون تومان است؟

- no answer
- شرط «products.price between 1000000 و 3000000» با عددهای سؤال شما نمی‌خواند.
- Expected: 1 rows: خاتم شیراز
- Result: 

### P5. مشتری‌هایی که بعد از سال ۲۰۲۴ ثبت‌نام کرده‌اند چه کسانی هستند؟

- **wrong, no warning**
- `SELECT id, full_name, city, email, phone, registered_on FROM customers WHERE registered_on > ?` with `["2024-01-01"]`
- Expected: 41 rows: نادر جعفری; علی صادقی; سارا رحیمی …
- Result: 144 rows: 5, فاطمه شریفی, تبریز; 6, نگین محمودی, شیراز; 8, نادر جعفری, تهران …

### P6. کدام مشتریان تهران تا حالا سفارشی نداده‌اند؟

- correct
- `SELECT customers.id, customers.full_name, customers.city, customers.email, customers.phone, customers.registered_on FROM customers WHERE customers.city = ? AND NOT EXISTS (SELECT 1 FROM orders WHERE orders.customer_id = customers.id)` with `["تهران"]`
- Expected: 8 rows: مریم عباسی; لیلا نوری; نادر اکبری …
- Result: 8 rows: 3, مریم عباسی, تهران; 20, لیلا نوری, تهران; 94, نادر اکبری, تهران …

### P7. سفارش‌های ارسال‌شدهٔ مشتریان اصفهان را نشان بده.

- correct
- `SELECT orders.id, orders.customer_id, orders.order_date, orders.status, orders.total_amount FROM orders JOIN customers ON orders.customer_id = customers.id WHERE orders.status = ? AND customers.city = ?` with `["shipped", "اصفهان"]`
- Expected: 31 rows: 43; 61; 197 …
- Result: 31 rows: 43, 172, 2024-02-10; 61, 217, 2024-02-21; 197, 215, 2024-05-10 …

### P8. در سال ۲۰۲۴ چند سفارش داشته‌ایم؟

- correct
- `SELECT strftime('%Y', order_date), count(*) FROM orders WHERE strftime('%Y', order_date) = ? GROUP BY strftime('%Y', order_date)` with `["2024"]`
- Expected: 1 rows: 839
- Result: 1 rows: 2024, 839

### P9. گران‌ترین محصول چه قیمتی دارد؟

- correct
- `SELECT max(price) FROM products`
- Expected: 1 rows: 56000000
- Result: 1 rows: 56000000

### P10. جمع فروش هر ماه سال ۲۰۲۴ چقدر بوده؟

- correct
- `SELECT strftime('%Y-%m', order_date), sum(total_amount) FROM orders WHERE strftime('%Y', order_date) = ? GROUP BY strftime('%Y-%m', order_date)` with `["2024"]`
- Expected: 12 rows: 2024-01, 730715000; 2024-02, 1245920000; 2024-03, 1324240000 …
- Result: 12 rows: 2024-01, 730715000; 2024-02, 1245920000; 2024-03, 1324240000 …

### P11. میانگین موجودی انبار محصولات هر دسته چقدر است؟

- correct
- `SELECT categories.id, categories.name, avg(products.stock) FROM products JOIN categories ON products.category_id = categories.id GROUP BY categories.id, categories.name`
- Expected: 8 rows: کتاب, 13.6; دیجیتال, 12.6; لوازم خانگی, 14 …
- Result: 8 rows: 1, کتاب, 13.6; 2, دیجیتال, 12.6; 3, لوازم خانگی, 14 …

### P12. چند مشتری تهرانی ایمیل ندارند؟

- correct
- `SELECT city, count(*) FROM customers WHERE city = ? AND email IS NULL AND email IS NULL GROUP BY city` with `["تهران"]`
- Expected: 1 rows: 5
- Result: 1 rows: تهران, 5

### P13. در هر سال مجموع مبلغ سفارش‌ها چقدر بوده است؟

- correct
- `SELECT strftime('%Y', order_date), sum(total_amount) FROM orders GROUP BY strftime('%Y', order_date)`
- Expected: 2 rows: 2024, 21320355000; 2025, 42033985000
- Result: 2 rows: 2024, 21320355000; 2025, 42033985000

### P14. از محصولات دستهٔ کتاب مجموعاً چند عدد فروخته شده است؟

- correct
- `SELECT categories.name, sum(order_items.quantity) FROM order_items JOIN products ON order_items.product_id = products.id JOIN categories ON products.category_id = categories.id WHERE categories.name = ? GROUP BY categories.name` with `["کتاب"]`
- Expected: 1 rows: 2040
- Result: 1 rows: کتاب, 2040

### P15. پرفروش‌ترین محصول از نظر تعداد کدام است؟

- correct
- `SELECT products.id, products.name, sum(order_items.quantity) FROM order_items JOIN products ON order_items.product_id = products.id GROUP BY products.id, products.name ORDER BY 3 DESC LIMIT ?` with `[1]`
- Expected: 1 rows: پازل ایران, 850
- Result: 1 rows: 36, پازل ایران, 850

### P16. سه شهری که بیشترین مبلغ سفارش را داشته‌اند نام ببر.

- **wrong, no warning**
- `SELECT customers.city, max(orders.total_amount) FROM orders JOIN customers ON orders.customer_id = customers.id GROUP BY customers.city ORDER BY 2 DESC LIMIT ?` with `[3]`
- Expected: 3 rows: تهران, 15054830000; مشهد, 14311135000; اصفهان, 9626125000
- Result: 3 rows: مشهد, 300950000; تبریز, 267780000; شیراز, 238570000

### P17. کدام مشتری بیشترین تعداد سفارش را ثبت کرده است؟

- correct
- `SELECT customers.id, customers.full_name, count(*) FROM orders JOIN customers ON orders.customer_id = customers.id GROUP BY customers.id, customers.full_name ORDER BY 3 DESC LIMIT ?` with `[1]`
- Expected: 1 rows: لیلا شریفی, 27
- Result: 1 rows: 23, لیلا شریفی, 27

### P18. آخرین سفارش در چه تاریخی ثبت شده است؟

- no answer
- تاریخ «2022-01-01» در سؤال شما نیامده است. بازهٔ دقیق را بنویسید.
- Expected: 1 rows: 2025-12-31
- Result: 

### P19. دسته‌ها را بر اساس میانگین قیمت از کم به زیاد مرتب کن.

- correct
- `SELECT categories.id, categories.name, avg(products.price) FROM products JOIN categories ON products.category_id = categories.id GROUP BY categories.id, categories.name ORDER BY 3 ASC`
- Expected: 8 rows: کتاب, 677000; مواد غذایی, 770000; اسباب‌بازی, 1128000 …
- Result: 8 rows: 1, کتاب, 677000; 5, مواد غذایی, 770000; 8, اسباب‌بازی, 1128000 …

### P20. مجموع مبلغ سفارش‌های تبریز و یزد را مقایسه کن.

- correct
- `SELECT customers.city, sum(orders.total_amount) FROM orders JOIN customers ON orders.customer_id = customers.id WHERE customers.city IN (?, ?) GROUP BY customers.city` with `["تبریز", "یزد"]`
- Expected: 2 rows: تبریز, 6657630000; یزد, 5549000000
- Result: 2 rows: تبریز, 6657630000; یزد, 5549000000

### Q1. بیماران اهل مشهد را نشان بده.

- correct
- `SELECT id, full_name, city, birth_date, insurance FROM patients WHERE city = ?` with `["مشهد"]`
- Expected: 24 rows: نرگس احمدی; رضا کریمی; سارا نوری …
- Result: 24 rows: 3, نرگس احمدی, مشهد; 6, رضا کریمی, مشهد; 9, سارا نوری, مشهد …

### Q2. نوبت‌های لغوشدهٔ سال ۲۰۲۵ را نشان بده.

- correct
- `SELECT id, patient_id, doctor_id, visit_date, status, fee FROM appointments WHERE status = ? AND strftime('%Y', visit_date) = ?` with `["cancelled", "2025"]`
- Expected: 34 rows: 25; 31; 60 …
- Result: 34 rows: 25, 31, 6; 31, 54, 4; 60, 31, 1 …

### Q3. کدام داروها کمتر از ۵۰ عدد موجودی دارند؟

- correct
- `SELECT id, name, price, stock FROM medicines WHERE stock < ?` with `[50]`
- Expected: 2 rows: استامینوفن; دیفن‌هیدرامین
- Result: 2 rows: 1, استامینوفن, 632000; 10, دیفن‌هیدرامین, 763000

### Q4. بیمارانی که بیمه ندارند چه کسانی هستند؟

- **wrong, no warning**
- `SELECT id, full_name, city, birth_date, insurance FROM patients`
- Expected: 34 rows: حسین موسوی; زهرا صادقی; رضا عباسی …
- Result: 120 rows: 1, نرگس صادقی, کرج; 2, حسین موسوی, قم; 3, نرگس احمدی, مشهد …

### Q5. چند پزشک متخصص قلب داریم؟

- correct
- `SELECT count(*) FROM doctors WHERE specialty = ?` with `["قلب"]`
- Expected: 1 rows: 4
- Result: 1 rows: 4

### Q6. هر پزشک چند نوبت داشته است؟

- correct
- `SELECT doctors.id, doctors.full_name, count(*) FROM appointments JOIN doctors ON appointments.doctor_id = doctors.id GROUP BY doctors.id, doctors.full_name`
- Expected: 15 rows: کیان صادقی, 39; امیر رضایی, 44; علی صادقی, 44 …
- Result: 15 rows: 1, کیان صادقی, 39; 2, امیر رضایی, 44; 3, علی صادقی, 44 …

### Q7. میانگین هزینهٔ ویزیت به تفکیک تخصص چقدر است؟

- correct
- `SELECT doctors.specialty, avg(appointments.fee) FROM appointments JOIN doctors ON appointments.doctor_id = doctors.id GROUP BY doctors.specialty`
- Expected: 5 rows: داخلی, 524482.76; قلب, 550377.36; پوست, 548272.25 …
- Result: 5 rows: داخلی, 524482.76; قلب, 550377.36; پوست, 548272.25 …

### Q8. در هر سال چند پزشک استخدام شده‌اند؟

- correct
- `SELECT strftime('%Y', hired_on), count(*) FROM doctors GROUP BY strftime('%Y', hired_on)`
- Expected: 5 rows: 2019, 2; 2020, 3; 2021, 4 …
- Result: 5 rows: 2019, 2; 2020, 3; 2021, 4 …

### Q9. سه شهری که بیشترین بیمار را دارند کدام‌اند؟

- correct
- `SELECT city, count(*) FROM patients GROUP BY city ORDER BY 2 DESC LIMIT ?` with `[3]`
- Expected: 3 rows: تهران, 48; مشهد, 24; کرج, 20
- Result: 3 rows: تهران, 48; مشهد, 24; کرج, 20

### Q10. کدام دارو بیشترین تعداد تجویز را داشته است؟

- correct
- `SELECT medicines.id, medicines.name, count(*) FROM prescriptions JOIN medicines ON prescriptions.medicine_id = medicines.id GROUP BY medicines.id, medicines.name ORDER BY 3 DESC LIMIT ?` with `[1]`
- Expected: 1 rows: استامینوفن, 87
- Result: 1 rows: 1, استامینوفن, 87
