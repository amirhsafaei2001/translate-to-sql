"""Tell the address of a database server from the path of a SQLite file."""

from .mysql import MySQLAddress
from .postgres import PostgresAddress

SCHEMES = {"postgresql": PostgresAddress, "postgres": PostgresAddress, "mysql": MySQLAddress}


def is_server(database: object) -> bool:
    return isinstance(database, str) and database.split("://")[0] in SCHEMES and "://" in database


def parse_address(url: str) -> PostgresAddress | MySQLAddress:
    """Raises ValueError for a wrong address, or one with a password in it."""
    return SCHEMES[url.split("://")[0]].parse(url)
