"""Settings: one optional TOML file. Nothing in it can relax the SELECT-only rule."""

import json
import os
import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path
from urllib.parse import urlsplit

from translate_to_sql.database.address import is_server, parse_address
from translate_to_sql.language.locale import t


def database_name(settings: "Settings") -> str:
    """What to call the database on the page. Never the address: it names users and hosts."""
    if isinstance(settings.database, str):
        return parse_address(settings.database).name
    return settings.database.name


DEFAULT_FILE = Path(__file__).resolve().parents[2] / "config.toml"


class ConfigError(Exception):
    """The settings file is wrong. The message is for the user."""


@dataclass(frozen=True)
class Settings:
    database: Path | str = Path("data/shop.db")  # a file, or the address of a server
    tables: tuple[str, ...] = ()
    hidden_columns: tuple[str, ...] = ()  # "table.column"
    words: tuple[str, ...] = ()  # "word = table" or "word = table.column"
    model: str = "llama3.1:8b"
    ollama_url: str = "http://127.0.0.1:11434"
    model_timeout_seconds: int = 300
    preview: bool = True
    max_rows: int = 1000
    max_seconds: int = 10
    port: int = 8790


LISTS = ("tables", "hidden_columns", "words")
RANGES = {
    "model_timeout_seconds": (1, 3600),
    "max_rows": (1, 10_000),
    "max_seconds": (1, 60),
    "port": (1024, 65_535),
}

TEMPLATE = """\
# Settings of Translate To SQL. Every value is optional.

# A SQLite file, or a PostgreSQL or MySQL address without the password:
#   database = "postgresql://reader@localhost:5432/shop"
#   database = "postgresql://reader@db.example.com/shop?schema=sales"
#   database = "mysql://reader@localhost:3306/shop"
# A relative path starts at the folder of this file.
database = {database}

# Tables that may be read. Empty: all, except those with a password or token column.
tables = {tables}

# Columns closed to every query, even in a condition, such as ["customers.phone"].
# List personal columns here before a cloud agent connects over MCP.
hidden_columns = {hidden_columns}

# What your words mean in this database, such as ["مشتری = clients", "دریافتی = invoices.paid"].
# Common words are known already. Add those that lead to a wrong table or column.
words = {words}

# A model installed in Ollama
model = {model}
ollama_url = {ollama_url}
model_timeout_seconds = {model_timeout_seconds}

# Show the SQL before running it. With false, checked queries without warnings run at once.
preview = {preview}

# Limits of each query
max_rows = {max_rows}
max_seconds = {max_seconds}

# The app opens at http://127.0.0.1:<port>
port = {port}

# This version runs SELECT only. That is fixed in the code and has no setting.
"""


def load(path: Path) -> Settings:
    path = Path(path)
    try:
        values = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        raise ConfigError(t(f"فایل تنظیمات {path.name} خوانده نشد؛ قالب TOML آن درست نیست.", f"{path.name} is not valid TOML.")) from None
    known = {f.name: f.default for f in fields(Settings)}
    for name, value in values.items():
        if name not in known:
            raise ConfigError(t(f"تنظیم «{name}» شناخته‌شده نیست.", f"Unknown setting: {name}."))
        expected = str if name == "database" else list if name in LISTS else type(known[name])
        if type(value) is not expected or (
            name in LISTS and not all(isinstance(v, str) for v in value)
        ):
            raise ConfigError(t(f"مقدار تنظیم «{name}» از نوع درست نیست.", f"The setting {name} has the wrong type."))
        if name in RANGES and not RANGES[name][0] <= value <= RANGES[name][1]:
            low, high = RANGES[name]
            raise ConfigError(t(
                    f"مقدار تنظیم «{name}» باید بین {low} و {high} باشد.",
                    f"The setting {name} must be between {low} and {high}.",
                ))
    settings = Settings(**values | {name: tuple(values.get(name, ())) for name in LISTS})
    if urlsplit(settings.ollama_url).scheme not in ("http", "https"):
        raise ConfigError(t(
                "تنظیم «ollama_url» باید با http:// یا https:// شروع شود.",
                "The setting ollama_url must start with http:// or https://.",
            ))
    if is_server(settings.database):
        check_address(settings.database)
        return settings
    return replace(settings, database=(path.resolve().parent / settings.database).resolve())


def check_address(url: str) -> None:
    try:
        parse_address(url)
    except ValueError as error:
        if "password" in str(error):
            text = t(
                "رمز دیتابیس را در نشانی ننویسید. برنامه هنگام شروع آن را می‌پرسد.",
                "Do not write the password in the database address. The app asks for it at the start.",
            )
        else:
            text = t("نشانی دیتابیس درست نیست.", "The database address is not valid.")
        raise ConfigError(text) from None


def save(path: Path, settings: Settings) -> None:
    """Rewrite the whole file, so that its comments always describe it. Never half-written."""
    values = {f.name: getattr(settings, f.name) for f in fields(Settings)}
    if isinstance(settings.database, Path):
        values["database"] = settings.database.as_posix()
    values |= {name: list(values[name]) for name in LISTS}
    # JSON strings, numbers, booleans and lists of strings are valid TOML.
    text = TEMPLATE.format(**{k: json.dumps(v, ensure_ascii=False) for k, v in values.items()})
    draft = Path(path).with_suffix(".new")
    draft.write_text(text, encoding="utf-8", newline="\n")
    os.replace(draft, path)
