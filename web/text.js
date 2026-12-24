// Every word of the page, in both languages.

const WORDS = {
  ask: ["از داده‌ها چه می‌خواهید بدانید؟", "What do you want to know from the data?"],
  submit: ["ساخت SQL", "Write the SQL"],
  stop: ["توقف", "Stop"],
  readOnly: ["فقط خواندنی", "read-only"],
  settings: ["تنظیمات", "Settings"],
  openSettings: ["باز کردن تنظیمات", "open settings"],
  other: ["English", "فارسی"],
  previewOn: ["پیش‌نمایش روشن", "Preview on"],
  previewOff: ["پیش‌نمایش خاموش", "Preview off"],
  previewTitle: ["پیش‌نمایش پیش از اجرا", "Preview before running"],
  previewHelp: ["اگر خاموش باشد، پرس‌وجوی معتبر و بدون هشدار بلافاصله اجرا می‌شود.", "When off, a checked query without warnings runs at once."],
  model: ["مدل Ollama", "Ollama model"],
  state: ["وضعیت", "Status"],
  statements: ["دستورهای مجاز", "Allowed statements"],
  locked: ["در این نسخه فقط SELECT اجرا می‌شود. این قفل تنظیمی ندارد و باز نمی‌شود.", "This version runs SELECT only. The lock has no setting and cannot be opened."],
  close: ["بستن", "Close"],
  previewArea: ["پیش‌نمایش SQL", "SQL preview"],
  resultArea: ["نتیجه", "Result"],
  offline: ["ارتباط با برنامه قطع است. برنامه را دوباره اجرا کنید.", "The app cannot be reached. Start it again."],
  cutOff: ["ارتباط پیش از رسیدن پاسخ قطع شد. دوباره تلاش کنید.", "The connection closed before the answer came. Try again."],
  tables: ["جدول‌هایی که می‌توانم بخوانم", "Tables I can read"],
  patience: ["مدل روی همین رایانه اجرا می‌شود و ممکن است بیش از یک دقیقه طول بکشد.", "The model runs on this computer and may need more than a minute."],
  seconds: ["{0} ثانیه", "{0} s"],
  reads: ["از اینجا می‌خواند", "Reads from"],
  limits: ["حداکثر {0} ردیف و {1} ثانیه", "At most {0} rows and {1} seconds"],
  bound: ["مقدار جداگانه فرستاده می‌شود و بخشی از SQL نیست", "The value is sent separately and is not part of the SQL"],
  ifRight: ["اگر این برداشت درست است، اجرا کنید؛ وگرنه سؤال یا SQL را اصلاح کنید.", "If this reading is right, run it. Otherwise change the question or the SQL."],
  run: ["اجرا", "Run"],
  runAgain: ["اجرای دوباره", "Run again"],
  running: ["اجرا روی دیتابیس", "Running on the database"],
  edit: ["ویرایش", "Edit"],
  cancel: ["لغو", "Cancel"],
  copy: ["کپی SQL", "Copy SQL"],
  copied: ["کپی شد", "Copied"],
  notCopied: ["کپی نشد؛ متن را انتخاب کنید", "Not copied; select the text"],
  yourAnswer: ["پاسخ شما", "Your answer"],
  continue: ["ادامه", "Continue"],
  value: ["مقدار {0}", "Value {0}"],
  text: ["متن", "Text"],
  number: ["عدد", "Number"],
  empty: ["خالی", "Empty"],
  kindOf: ["نوع {0}", "Kind of {0}"],
  sqlText: ["متن SQL", "SQL text"],
  editHelp: ["SQL را اصلاح کنید. پیش از اجرا دوباره بررسی و توضیح داده می‌شود.", "Change the SQL. It is checked and explained again before it runs."],
  check: ["بررسی SQL", "Check the SQL"],
  notNumber: ["مقدار {0} عدد نیست. عدد بنویسید یا نوع آن را متن کنید.", "Value {0} is not a number. Write a number or change its kind to text."],
  back: ["انصراف", "Go back"],
  rows: ["{0} ردیف", "{0} rows"],
  more: ["؛ ردیف‌های بیشتری هم هست و نمایش داده نشده", "; more exist and are not shown"],
  none: ["هیچ ردیفی با این شرط‌ها پیدا نشد", "No rows fit these conditions"],
  answer: ["پاسخ", "Answer"],
  resultTable: ["جدول نتیجه", "Result table"],
  shortened: ["متن یا دادهٔ باینری بعضی خانه‌ها کوتاه شده است.", "Long text or binary data in some cells was cut."],
  stopped: ["متوقف شد. چیزی اجرا نشد.", "Stopped. Nothing was run."],
  forExample: ["مثلاً", "For example"],
  example1: ["مشتریان {0} را فهرست کن", "List the customers in {0}"],
  example2: ["در هر شهر چند مشتری داریم؟", "How many customers are there in each city?"],
  example3: ["سه محصولی که موجودی انبارشان از همه بیشتر است کدام‌اند؟", "Which three products have the most stock?"],
  anyExample: ["تعداد {0} به تفکیک {1} را نشان بده", "Show the number of {0} per {1}"],
  checking: ["بررسی درخواست", "Checking the request"],
  waiting: ["در نوبت؛ مدل مشغول سؤال دیگری است", "Waiting; the model is busy with another question"],
  reading: ["مدل سؤال و ساختار دیتابیس را می‌خواند", "The model reads the question and the tables"],
  writing: ["مدل طرح پرس‌وجو را می‌نویسد", "The model writes a query plan"],
  matching: ["تطبیق طرح با متن سؤال", "Comparing the plan with the question"],
  correcting: ["طرح با سؤال نمی‌خواند؛ مدل آن را اصلاح می‌کند", "The plan does not fit; the model corrects it"],
  validating: ["ساخت SQL و بررسی امنیتی", "Writing the SQL and checking its safety"],
};

/** The visitor's own choice, else their time zone, else the language of the browser. */
function firstLanguage() {
  try {
    const saved = localStorage.getItem("language");
    if (saved === "fa" || saved === "en") return saved;
  } catch {
    // Storage may be closed; the guess below still works.
  }
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const persian = zone === "Asia/Tehran" || zone === "Asia/Kabul" || navigator.language.startsWith("fa");
  return persian ? "fa" : "en";
}

let language = firstLanguage();

export const currentLanguage = () => language;

export function chooseLanguage(name) {
  language = name;
  try {
    localStorage.setItem("language", name);
  } catch {
    // The choice then lasts until the page is closed.
  }
}

export function t(key, ...values) {
  const text = WORDS[key]?.[language === "fa" ? 0 : 1] ?? key;
  return text.replace(/\{(\d)\}/g, (_, i) => values[i]);
}
