# راهنمای PostgreSQL

[English](postgresql.md)

## کاربری بسازید که فقط بخواند

برنامه همیشه تراکنش فقط‌خواندنی باز می‌کند. با این حال کاربر فقط‌خواندنی بهترین محافظ است، چون حتی اگر این برنامه نقصی داشته باشد کار می‌کند. یک بار با مالک دیتابیس اجرا کنید:

```sql
CREATE ROLE reader LOGIN PASSWORD 'choose-a-password';
GRANT CONNECT ON DATABASE shop TO reader;
GRANT USAGE ON SCHEMA public TO reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO reader;
```

برای بیرون نگه داشتن یک ستون شخصی، فقط ستون‌های دیگر را بدهید: `GRANT SELECT (id, city) ON customers TO reader;`

کاربر superuser، یا کاربری که به فایل‌های سرور دسترسی دارد، پذیرفته نمی‌شود.

## اتصال

```
.\start.bat postgresql://reader@localhost:5432/shop
```

در Linux: `sh start.sh postgresql://...`. نشانی در `config.toml` می‌ماند، ولی رمز هرگز ذخیره نمی‌شود. برنامه در هر شروع آن را می‌پرسد و فقط در حافظه نگه می‌دارد. برای برنامه‌هایی که بدون ترمینال شروع می‌شوند، مثل کلاینت‌های MCP، از [فایل رمز](https://www.postgresql.org/docs/current/libpq-pgpass.html) یا متغیر `TRANSLATE_TO_SQL_DB_PASSWORD` استفاده کنید.

| بخش نشانی | معنا |
|---|---|
| `?schema=sales` | schema موردنظر؛ هر بار یکی، پیش‌فرض `public` |
| `?sslmode=verify-full` | هر حالت libpq. برای رایانه‌های دیگر پیش‌فرض `require` است |
| `?sslrootcert=...` | فایل گواهی برای `verify-ca` و `verify-full` |

`require` اتصال را رمز می‌کند، ولی هویت سرور را ثابت نمی‌کند؛ `verify-full` می‌کند.

## چه چیزی بین سؤال و دادهٔ شماست

1. متن باید یک `SELECT` باشد و فقط از نحو و توابع شناخته‌شدهٔ امن ساخته شده باشد.
2. متنی که اجرا می‌شود از روی شکل پارس‌شده دوباره نوشته می‌شود. نام جدول‌ها schema می‌گیرد و جدولی که ستون پنهان دارد، با زیرپرس‌وجویی بدون آن ستون‌ها جایگزین می‌شود.
3. `EXPLAIN` خود PostgreSQL نباید جدولی بیرون از فهرست مجاز نام ببرد.
4. پرس‌وجو در تراکنش `READ ONLY`، با search path خالی و سقف زمان اجرا می‌شود.

پس SQL روی صفحه و SQL در لاگ سرور شما ممکن است از نظر شکل فرق کنند.

## محدودیت‌ها

- جدول، جدول پارتیشن‌بندی‌شده، view و materialized view خوانده می‌شوند؛ foreign table نه.
- نمایی که جدول بسته یا ستون پنهان را می‌خواند، خودش هم بسته است.
- فقط توابع رایج مجازند. عملگرهای JSON، آرایه، جست‌وجوی متنی و توابع خودتان رد می‌شوند.
- نوع‌های افزونه‌ها، مثل `citext`، ممکن است متفاوت مقایسه شوند، چون search path خالی است.
