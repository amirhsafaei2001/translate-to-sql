"""Install what is missing, check everything and start. Called by start.bat and start.sh.

    start               start with the current database (at first, the sample)
    start my-data.db    use this SQLite file from now on
    start postgresql://reader@host/shop
    start mysql://reader@host/shop
                        use this database; the password is asked for, never stored
    start --check       only check, and say what is missing
    start --mcp         print the MCP configuration for this computer

Uses only the standard library, because nothing else exists before the first run.
Everything is installed inside the project's own .venv folder.
"""

import argparse
import getpass
import hashlib
import json
import locale
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STAMP = "installed.txt"


class Stop(Exception):
    """Cannot continue. The message is for the user."""


def language() -> str:
    """Persian on computers set to Iranian time or a Persian locale, otherwise English."""
    names = " ".join(filter(None, [*locale.getlocale(), os.environ.get("LANG")])).lower()
    persian = time.timezone == -12600 or names.startswith(("fa", "persian"))
    return os.environ.get("TRANSLATE_TO_SQL_LANGUAGE") or ("fa" if persian else "en")


def t(persian: str, english: str) -> str:
    return persian if language() == "fa" else english


def check_python() -> None:
    if tuple(sys.version_info[:2]) < (3, 12):
        found = ".".join(map(str, sys.version_info[:2]))
        raise Stop(t(f"Python 3.12 یا بالاتر لازم است؛ نسخهٔ فعلی {found} است. از python.org نصب کنید.", f"Python 3.12 or newer is needed; this is {found}. Get it from python.org."))


def python_in(root: Path) -> Path:
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def install(root: Path) -> None:
    """Create .venv and install the pinned packages, unless that is already done."""
    wanted = hashlib.sha256((root / "requirements.txt").read_bytes()).hexdigest()
    stamp, python = root / ".venv" / STAMP, python_in(root)
    works = python.exists() and _run([str(python), "-c", ""]).returncode == 0
    if works and stamp.exists() and stamp.read_text(encoding="utf-8") == wanted:
        _link_source(root)
        return
    print(t("نصب اولیه؛ فقط همین بار و حدود یک تا سه دقیقه. اینترنت لازم است.", "First run: installing, one to three minutes. This needs the internet, once."), flush=True)
    if not works and _run([sys.executable, "-m", "venv", "--clear", str(root / ".venv")]).returncode:
        raise Stop(
            t(
                "ساخت محیط Python ناموفق بود. در Debian و Ubuntu اول اجرا کنید: ",
                "Creating the Python environment failed. On Debian and Ubuntu, first run: ",
            )
            + "sudo apt install python3-venv"
        )
    pip = [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--quiet"]
    done = _run([*pip, "-r", str(root / "requirements.txt")])
    if done.returncode:
        reason = (done.stderr.strip().splitlines() or ["?"])[-1]
        raise Stop(t(f"نصب پکیج‌ها ناموفق بود. اینترنت را بررسی و دوباره اجرا کنید.\n{reason}", f"Installing the packages failed. Check the internet connection and start again.\n{reason}"))
    _link_source(root)
    stamp.write_text(wanted, encoding="utf-8")


def _link_source(root: Path) -> None:
    """Lets "python -m translate_to_sql..." work from any folder, for MCP clients too.

    Repeated at every start, so that a moved project folder repairs itself.
    """
    wanted = f"{root / 'src'}\n"
    for packages in (root / ".venv").glob("[Ll]ib/**/site-packages"):
        link = packages / "translate_to_sql.pth"
        if not link.exists() or link.read_text(encoding="utf-8") != wanted:
            link.write_text(wanted, encoding="utf-8")


def _run(command: list[str]) -> subprocess.CompletedProcess:
    env = os.environ | {"PYTHONUTF8": "1"}
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    except OSError as error:
        return subprocess.CompletedProcess(command, 1, "", str(error))


# --- from here on the packages exist


def choose_database(config: Path, name: str) -> None:
    from dataclasses import replace

    from translate_to_sql.config import check_address, load, save
    from translate_to_sql.database.address import is_server
    from translate_to_sql.database.schema import DatabaseError, read_schema

    if is_server(name):
        settings = replace(load(config), database=name, tables=(), hidden_columns=(), words=())
        check_address(name)
        save(config, settings)
        return
    path = Path(name).resolve()
    try:
        tables = read_schema(path).tables
    except DatabaseError:
        raise Stop(t(f"«{path.name}» یک فایل SQLite قابل خواندن نیست.", f"{path.name} is not a readable SQLite file.")) from None
    if not tables:
        raise Stop(t(f"«{path.name}» هیچ جدولی ندارد.", f"{path.name} has no tables."))
    save(config, replace(load(config), database=path, tables=(), hidden_columns=(), words=()))


def ask_password(config: Path) -> None:
    """Ask for the password of the server if nothing else provides it. It lives in memory only."""
    from translate_to_sql.config import load
    from translate_to_sql.database import mysql, postgres
    from translate_to_sql.database.address import is_server, parse_address
    from translate_to_sql.database.schema import DatabaseError
    from translate_to_sql.database.server import PASSWORD

    database = load(config).database
    if not is_server(database) or os.environ.get(PASSWORD) or not sys.stdin.isatty():
        return
    address = parse_address(database)
    connect = {"mysql": mysql.connect, "postgres": postgres.connect}[address.dialect]
    try:
        connect(address).close()  # a password file may already be enough
    except DatabaseError:
        name = address.name
        prompt = t(f"رمز دیتابیس {name} (نمایش داده نمی‌شود): ", f"Password for {name} (not shown): ")
        os.environ[PASSWORD] = getpass.getpass(prompt)


def prepare_sample(config: Path) -> None:
    """On the first run choose the sample in the user's language; build it if it is in use."""
    from dataclasses import replace

    from sample.build import build
    from translate_to_sql.config import load, save

    folder = config.resolve().parent / "data"
    samples = {"fa": folder / "shop.db", "en": folder / "shop-en.db"}
    if not config.exists() and language() == "en":
        save(config, replace(load(config), database=samples["en"]))
    for name, sample in samples.items():
        if load(config).database == sample and not sample.exists():
            build(sample, name)


def already_running(port: int) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/v1/openapi.json", timeout=2) as reply:
            return json.load(reply)["info"]["title"] == "Translate To SQL"
    except (OSError, ValueError, KeyError, TypeError):
        return False


def mcp_configuration(root: Path) -> str:
    entry = {
        "command": python_in(root).as_posix(),
        "args": ["-X", "utf8", "-m", "translate_to_sql.mcp_server"],
    }
    return json.dumps({"mcpServers": {"translate-to-sql": entry}}, ensure_ascii=False, indent=2)


def start(options: argparse.Namespace) -> int:
    from translate_to_sql.api.__main__ import serve
    from translate_to_sql.config import ConfigError, load
    from translate_to_sql.language.locale import set_default
    from translate_to_sql.service import Service

    set_default(language())

    config = ROOT / "config.toml"
    try:
        if options.database:
            choose_database(config, options.database)
        if options.mcp:
            print(mcp_configuration(ROOT))
            return 0
        prepare_sample(config)
        ask_password(config)
        if options.check:
            checks = Service(config).health().checks
            for check in checks:
                print("✓" if check.ok else "✗", check.message)
            return int(not all(check.ok for check in checks))
        port = load(config).port
        if already_running(port):
            print(t("برنامه از قبل در حال اجراست.", "The app is already running."))
            if options.database:
                print(t("برای باز شدن دیتابیس تازه، پنجرهٔ قبلی را ببندید و دوباره اجرا کنید.", "To open the new database, close the earlier window and start again."))
            if not options.no_browser:
                webbrowser.open(f"http://127.0.0.1:{port}")
            return 0
        serve(config, on_ready=None if options.no_browser else webbrowser.open)
    except ConfigError as error:
        raise Stop(str(error)) from None
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="start", description="Translate To SQL")
    parser.add_argument("database", nargs="?", help="SQLite file, or postgresql:// or mysql:// address to use from now on")
    parser.add_argument("--check", action="store_true", help="only check the prerequisites")
    parser.add_argument("--mcp", action="store_true", help="print the MCP configuration")
    parser.add_argument("--no-browser", action="store_true", help="do not open the page")
    parser.add_argument("--installed", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    try:
        if options.installed:
            return start(options)
        check_python()
        install(ROOT)
        # Continue inside .venv, where the packages are.
        command = [str(python_in(ROOT)), "-X", "utf8", str(ROOT / "launch.py"), "--installed"]
        return subprocess.call([*command, *sys.argv[1:]])
    except Stop as stop:
        print(f"✗ {stop}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
