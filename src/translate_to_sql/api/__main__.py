"""Run the API on this computer only: python -m translate_to_sql.api [config.toml]"""

import socket
import sys
from collections.abc import Callable
from pathlib import Path

import uvicorn

from translate_to_sql.config import DEFAULT_FILE, ConfigError
from translate_to_sql.language.locale import t
from translate_to_sql.logs import log_to_file
from translate_to_sql.service import Service

from .app import create_app


def main() -> None:
    serve(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_FILE)


def serve(config: Path, on_ready: Callable[[str], object] | None = None) -> None:
    """Run until stopped. Calls on_ready with the address once the page can be opened."""
    try:
        service = Service(config)
    except ConfigError as error:
        sys.exit(str(error))
    port = service.settings.port
    try:
        listener = socket.create_server(("127.0.0.1", port))
    except OSError:
        sys.exit(
            t(
                f"پورت {port} را برنامهٔ دیگری گرفته است. "
                f"در فایل {config.name} مقدار port را عوض کنید؛ مثلاً port = {port + 1}",
                f"Another program uses port {port}. "
                f"Change port in {config.name}, for example port = {port + 1}",
            )
        )
    log_to_file(config.parent, "api")
    for check in service.health().checks:
        print("✓" if check.ok else "✗", check.message)
    address = f"http://127.0.0.1:{port}"
    print(f"{address}  (MCP: {address}/mcp)", flush=True)
    server = uvicorn.Config(
        create_app(service), log_level="warning", proxy_headers=False, server_header=False
    )
    if on_ready:
        on_ready(address)  # the port is already open, so an early browser simply waits
    uvicorn.Server(server).run(sockets=[listener])


if __name__ == "__main__":
    main()
