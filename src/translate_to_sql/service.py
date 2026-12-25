"""Settings plus engine, shared by every entrance (API, MCP). Holds no SQL logic."""

import shutil
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from translate_to_sql.config import Settings, database_name, load, save
from translate_to_sql.database.schema import DatabaseError
from translate_to_sql.engine import Engine, Proposal, Watcher, nobody
from translate_to_sql.language.locale import t
from translate_to_sql.language.model import ModelError, OllamaModel, installed_models
from translate_to_sql.security import Limits, QueryResult

WAITING_QUESTIONS = 4  # one is answered at a time; a local model gains nothing from more
RUNNING_QUERIES = 4


class Busy(Exception):
    """Too many requests at once."""


class UnknownModel(Exception):
    """The model is not installed in Ollama."""


def find_ollama() -> str | None:
    """The Ollama program, whether or not it is running."""
    usual = Path.home() / "AppData/Local/Programs/Ollama/ollama.exe"
    return shutil.which("ollama") or (str(usual) if usual.exists() else None)


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    message: str


@dataclass(frozen=True)
class Health:
    checks: tuple[Check, ...]
    models: tuple[str, ...]  # installed in Ollama


class Service:
    def __init__(self, config: Path):
        self.config = Path(config)
        self.settings: Settings = load(self.config)
        self._engine: Engine | None = None
        self._lock = threading.Lock()
        self._questions = threading.Semaphore(WAITING_QUESTIONS)
        self._queries = threading.Semaphore(RUNNING_QUERIES)
        self._model = threading.Lock()

    @property
    def engine(self) -> Engine:
        """Opened on first use, so a missing file can be fixed without a restart."""
        with self._lock:
            if self._engine is None:
                s = self.settings
                try:
                    self._engine = Engine(
                        s.database,
                        self._make_model(s),
                        list(s.tables) or None,
                        Limits(seconds=s.max_seconds, rows=s.max_rows),
                        s.hidden_columns,
                        s.words,
                    )
                except ValueError:
                    raise DatabaseError("A table or column in the settings does not exist.") from None
            return self._engine

    def ask(
        self,
        question: str,
        clarification: str = "",
        *,
        preview: bool = False,
        watch: Watcher = nobody,
    ) -> tuple[Proposal, QueryResult | None]:
        """A caller may ask for a preview, but only the settings can switch it off."""
        engine = self.engine
        with _admitted(self._questions):
            if self._model.locked():
                watch("waiting")
            with self._model:
                return engine.answer(
                    question, clarification, preview=preview or self.settings.preview, watch=watch
                )

    def run(self, sql: str, params: list) -> QueryResult:
        engine = self.engine
        with _admitted(self._queries):
            return engine.run(sql, params)

    def change(self, *, preview: bool | None = None, model: str | None = None) -> Settings:
        if model is not None and model not in installed_models(self.settings.ollama_url):
            raise UnknownModel(model)
        with self._lock:
            settings = self.settings
            if preview is not None:
                settings = replace(settings, preview=preview)
            if model is not None:
                settings = replace(settings, model=model)
            save(self.config, settings)
            self.settings = settings
            if self._engine and model is not None:
                self._engine.model = self._make_model(settings)
        return settings

    def health(self) -> Health:
        """Is everything a question needs in place? Messages say what to do."""
        name = database_name(self.settings)
        try:
            count = len(self.engine.catalog.tables)
            found = Check("database", True, t(
                    f"دیتابیس {name} باز شد؛ {count} جدول مجاز.",
                    f"Database {name} opened; {count} tables may be read.",
                ))
        except DatabaseError as error:
            found = Check("database", False, error.shown or _closed(name))
        except Exception:
            found = Check("database", False, _closed(name))
        model = self.settings.model
        try:
            installed = installed_models(self.settings.ollama_url)
        except ModelError:
            text = t(
                "Ollama نصب است ولی در حال اجرا نیست. برنامهٔ Ollama را اجرا کنید.",
                "Ollama is installed but not running. Start the Ollama app.",
            )
            if not find_ollama():
                text = t(
                    "Ollama پیدا نشد. آن را از ollama.com نصب و اجرا کنید.",
                    "Ollama was not found. Install it from ollama.com and start it.",
                )
            unknown = t(
                f"تا Ollama اجرا نشود، مدل {model} بررسی نمی‌شود.",
                f"The model {model} can be checked once Ollama runs.",
            )
            return Health(
                (found, Check("ollama", False, text), Check("model", False, unknown)), ()
            )
        ready = model in installed or f"{model}:latest" in installed
        text = t(f"مدل {model} نصب است.", f"The model {model} is installed.")
        if not ready:
            text = t(
                f"مدل {model} نصب نیست. اجرا کنید: ollama pull {model}",
                f"The model {model} is not installed. Run: ollama pull {model}",
            )
        reachable = Check("ollama", True, t("Ollama در دسترس است.", "Ollama is running."))
        return Health((found, reachable, Check("model", ready, text)), tuple(installed))

    @staticmethod
    def _make_model(settings: Settings) -> OllamaModel:
        return OllamaModel(settings.model, settings.ollama_url, settings.model_timeout_seconds)


def _closed(name: str) -> str:
    return t(
        f"دیتابیس {name} باز نشد. مسیر فایل و نام جدول‌ها و ستون‌ها را در تنظیمات بررسی کنید.",
        f"Database {name} did not open. Check its path and the table and column names in the settings.",
    )


@contextmanager
def _admitted(places: threading.Semaphore) -> Iterator[None]:
    if not places.acquire(blocking=False):
        raise Busy
    try:
        yield
    finally:
        places.release()
