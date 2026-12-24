# راهنمای API

با باز کردن `http://127.0.0.1:8790` در مرورگر، رابط وب دیده می‌شود. آن هم فقط از همین API استفاده می‌کند.

API نسخهٔ ۱ روی `http://127.0.0.1:8790/v1` و فقط از همین رایانه در دسترس است. سند OpenAPI در `/v1/openapi.json` و در [openapi.json](openapi.json) است.

## اجرا

API با خود برنامه اجرا می‌شود: `start.bat` در Windows یا `sh start.sh` در Linux. برای اجرا بدون باز شدن مرورگر، `--no-browser` را اضافه کنید. تنظیمات در [config.example.toml](../config.example.toml) توضیح داده شده‌اند.

همین سرور در نشانی `/mcp` به [MCP](mcp.fa.md) هم پاسخ می‌دهد.

## مسیرها

| روش و مسیر | کار |
|---|---|
| `GET /v1/health` | وضعیت دیتابیس، Ollama و مدل |
| `GET /v1/schema` | جدول‌ها و ستون‌های مجاز |
| `POST /v1/questions` | پرسش به SQL، توضیح و پیش‌نمایش |
| `POST /v1/questions/stream` | همان، با اعلام هر مرحله؛ هر خط یک JSON |
| `POST /v1/queries/validate` | بررسی و توضیح SQL، بدون اجرا |
| `POST /v1/queries/run` | اجرای امن SELECT |
| `GET /v1/settings` | تنظیمات و وضعیت امنیتی |
| `PATCH /v1/settings` | تغییر `preview` یا `model` |

بدنهٔ درخواست باید JSON با `Content-Type: application/json` باشد.

## مسیر معمول

**۱. پرسش**

```json
POST /v1/questions
{"question": "چند سفارش مرجوع شده است؟"}
```

بخشی از پاسخ:

```json
{
  "kind": "ready",
  "sql": "SELECT count(*) FROM \"orders\" WHERE \"orders\".\"status\" = ?",
  "params": ["returned"],
  "tables": {"orders": ["status"]},
  "warnings": [],
  "needs_confirmation": false,
  "limits": {"seconds": 10, "rows": 1000},
  "result": null
}
```

**۲. نمایش به کاربر و سپس اجرا** با همان `sql` و `params`:

```json
POST /v1/queries/run
{"sql": "SELECT count(*) FROM \"orders\" WHERE \"orders\".\"status\" = ?", "params": ["returned"]}
```

```json
{"columns": ["count(*)"], "rows": [[110]], "row_count": 1, "truncated": false, "shortened": false, "seconds": 0.0}
```

SQL هنگام اجرا از نو بررسی می‌شود. پیش‌نمایش مجوز اجرا نیست.

## اعلام مرحله‌ها

`/v1/questions/stream` هر مرحله را همان لحظه‌ای که شروع می‌شود می‌فرستد:

```
{"stage": "checking"}
{"stage": "reading"}
{"stage": "writing"}
{"stage": "matching"}
{"stage": "validating"}
{"stage": "done", "response": { ... همان پاسخ /v1/questions ... }}
```

مرحله‌های دیگر `waiting` (در نوبت)، `correcting` (اصلاح طرح) و `running` هستند. اگر خطایی رخ دهد خط آخر `{"stage": "error", "error": {"code", "message"}}` است. با قطع اتصال، مدل هم متوقف می‌شود.

## انواع پاسخ به پرسش

این‌ها خطای HTTP نیستند و با وضعیت 200 می‌آیند:

| `kind` | معنا | کار بعدی |
|---|---|---|
| `ready` | SQL آماده است | نمایش، سپس اجرا. اگر `needs_confirmation` درست است، `warnings` را اول نشان دهید |
| `clarify` | سؤال مبهم است | `message` را از کاربر بپرسید و پاسخ را در `clarification` همراه همان `question` بفرستید |
| `refused` | تغییر داده یا دسترسی غیرمجاز | `message` را نشان دهید |
| `unsupported` | در نسخهٔ فعلی قابل پاسخ نیست | `message` را نشان دهید |

## پیش‌نمایش

پیش‌نمایش پیش‌فرض روشن است. وقتی از تنظیمات خاموش شود، پرس‌وجوی بدون هشدار همان لحظه اجرا و در `result` برگردانده می‌شود. یک درخواست می‌تواند با `"preview": true` پیش‌نمایش را برای خودش روشن کند، ولی با `false` نمی‌تواند آن را خاموش کند.

## خطاها

همهٔ خطاها این شکل را دارند. برنامه باید `code` را بخواند؛ `message` برای کاربر است.

```json
{"error": {"code": "forbidden_data", "message": "این جدول یا ستون در فهرست مجاز نیست.", "details": ["Access to staff_accounts.id is not allowed."]}}
```

| وضعیت | `code` |
|---|---|
| 403 | `not_select`، `multiple_statements`، `forbidden_data`، `forbidden_function`، `forbidden_action`، `forbidden_host`، `forbidden_origin` |
| 404، 405 | `not_found`، `method_not_allowed` |
| 413، 415 | `too_large`، `json_only` |
| 422 | `invalid_request`، `syntax`، `empty`، `too_long`، `parameters`، `query_failed`، `unknown_model` |
| 429 | `busy` |
| 500 | `internal` |
| 503 | `database_unavailable`، `model_unavailable` |
| 504 | `timeout` |

## نکته‌ها

- پاسخ پرسش با مدل محلی ممکن است بیش از یک دقیقه طول بکشد؛ مهلت کلاینت را کوتاه نگذارید.
- عدد صحیح بزرگ‌تر از 2^53 و بی‌نهایت به‌صورت متن برمی‌گردند.
- API صفحهٔ ورود ندارد. هر برنامه‌ای که روی همین رایانه اجرا شود می‌تواند آن را صدا بزند؛ صفحه‌های وب بیگانه نمی‌توانند.
