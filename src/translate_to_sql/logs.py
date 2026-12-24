"""Event log: reasons and identifiers only, never questions, SQL or values."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def log_to_file(folder: Path, name: str) -> None:
    """Each kind of process has its own file, because they may run at the same time."""
    folder = folder / "logs"
    folder.mkdir(exist_ok=True)
    handler = RotatingFileHandler(
        folder / f"{name}.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8", delay=True
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log = logging.getLogger("translate_to_sql")
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    log.propagate = False  # the file only; an MCP client may show everything on stderr
