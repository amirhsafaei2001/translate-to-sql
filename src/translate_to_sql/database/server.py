"""What PostgreSQL and MySQL have in common, before a connection exists.

An address never holds a password: that comes from TRANSLATE_TO_SQL_DB_PASSWORD, and for
PostgreSQL also from the usual places of libpq (PGPASSWORD, the password file).
"""

from dataclasses import dataclass, field

from translate_to_sql.language.locale import t

from .schema import DatabaseError, Schema

PASSWORD = "TRANSLATE_TO_SQL_DB_PASSWORD"  # noqa: S105 - the name of a variable
LOCAL = {"localhost", "127.0.0.1", "::1", ""}
CONNECT_SECONDS = 5


@dataclass(frozen=True)
class ServerStructure:
    schema: Schema  # what the account may read
    relations: frozenset[str]  # every relation of the schema, readable or not
    every_column: dict[str, frozenset[str]]  # including those the account may not read
    # What each view reads, see policy.without_closed_views. None: cannot be found out.
    views: dict[str, frozenset[tuple[str | None, str | None]] | None]
    partitions: dict[str, frozenset[tuple[str, str]]] = field(default_factory=dict)


def cannot_connect(name: str) -> DatabaseError:
    # The original text may name users and hosts, so it is not passed on.
    return DatabaseError("Cannot connect.", t(
        f"به دیتابیس {name} وصل نشد. نشانی، نام کاربر و رمز را بررسی کنید.",
        f"Could not connect to {name}. Check the address, the user and the password.",
    ))  # fmt: skip


def too_powerful() -> DatabaseError:
    return DatabaseError("The account is too powerful.", t(
        "این کاربر دیتابیس مدیر سرور است یا به فایل‌های سرور دسترسی دارد. یک کاربر فقط‌خواندنی بسازید.",
        "This database user is an administrator or can reach server files. Create a read-only user.",
    ))  # fmt: skip


def driver_missing(name: str) -> DatabaseError:
    return DatabaseError(f"The {name} driver is missing.", t(
        f"درایور {name} نصب نیست. برنامه را با start دوباره اجرا کنید.",
        f"The {name} driver is not installed. Start the app again with the start script.",
    ))  # fmt: skip


def nothing_to_read(name: str) -> DatabaseError:
    return DatabaseError("Nothing to read.", t(
        f"در «{name}» جدولی نیست که این کاربر اجازهٔ خواندنش را داشته باشد.",
        f"{name} has no table that this user may read.",
    ))  # fmt: skip
