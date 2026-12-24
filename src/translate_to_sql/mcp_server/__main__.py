"""MCP over standard input and output: python -m translate_to_sql.mcp_server [config.toml]

For MCP over HTTP, run the API server and connect to its /mcp address.
"""

import sys
from pathlib import Path

from translate_to_sql.config import DEFAULT_FILE, ConfigError
from translate_to_sql.logs import log_to_file
from translate_to_sql.service import Service

from .server import create_server


def main() -> None:
    config = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_FILE
    try:
        service = Service(config)
    except ConfigError as error:
        sys.exit(str(error))
    # Standard output carries the protocol, so nothing else may be printed there.
    log_to_file(config.parent, "mcp")
    create_server(service).run("stdio")


if __name__ == "__main__":
    main()
