"""Messages exist in Persian and English. The caller may choose; otherwise the question decides."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

LANGUAGES = ("fa", "en")
_chosen: ContextVar[str | None] = ContextVar("language", default=None)


_default = "fa"  # for messages that belong to no question, such as those at the start


def set_default(language: str) -> None:
    global _default
    _default = language


def t(persian: str, english: str) -> str:
    return english if (_chosen.get() or _default) == "en" else persian


def current() -> str | None:
    return _chosen.get()


def language_of(text: str) -> str:
    return "fa" if re.search(r"[\u0600-\u06ff]", text) else "en"


def from_header(accept_language: str) -> str | None:
    first = accept_language.partition(",")[0].partition(";")[0].partition("-")[0].strip().lower()
    return first if first in LANGUAGES else None


@contextmanager
def use(language: str | None) -> Iterator[None]:
    token = _chosen.set(language)
    try:
        yield
    finally:
        _chosen.reset(token)
