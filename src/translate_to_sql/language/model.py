"""The local model. It returns text; nothing it says is trusted."""

import contextlib
import http.client
import json
import queue
import socket
import threading
import time
import urllib.request
from collections.abc import Callable
from typing import Protocol
from urllib.parse import urlsplit

from .locale import t

MAX_PROMPT = 16_000  # characters; Ollama silently cuts what does not fit its context
MAX_REPLY = 1_000_000
CONNECT_SECONDS = 5


def _unreachable() -> str:
    return t(
        "Ollama در دسترس نیست. برنامهٔ Ollama را اجرا کنید.",
        "Ollama cannot be reached. Start the Ollama app.",
    )


class ModelError(Exception):
    """The model cannot answer. The message is for the user."""


def installed_models(url: str, timeout: float = 3) -> list[str]:
    """Names of the models Ollama has. Raises ModelError when Ollama cannot be reached."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{url.rstrip('/')}/api/tags", timeout=timeout) as reply:
            return [m["name"] for m in json.loads(reply.read(MAX_REPLY))["models"]]
    except (OSError, ValueError, KeyError, TypeError):
        raise ModelError(_unreachable()) from None


Tick = Callable[[bool], None]  # told whether the model has started to write


class Model(Protocol):
    name: str

    def complete(
        self, system: str, messages: list[dict], schema: dict, tick: Tick
    ) -> str:
        """The reply. Calls tick a few times a second; if tick raises, the model is stopped."""


class OllamaModel:
    def __init__(self, name: str, url: str = "http://127.0.0.1:11434", timeout: float = 300):
        if urlsplit(url).scheme not in ("http", "https"):
            raise ValueError("The Ollama address must start with http:// or https://.")
        self.name, self.url, self.timeout = name, url.rstrip("/"), timeout

    def complete(
        self, system: str, messages: list[dict], schema: dict, tick: Tick
    ) -> str:
        if len(system) + sum(len(m["content"]) for m in messages) > MAX_PROMPT:
            raise ModelError(
                t(
                    "ساختار دیتابیس برای این مدل بزرگ است. جدول‌های مجاز را محدود کنید.",
                    "The database structure is too large for this model. Allow fewer tables.",
                )
            )
        body = {
            "model": self.name,
            "stream": True,
            "format": schema,
            "keep_alive": "30m",
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 400},
            "messages": [{"role": "system", "content": system}, *messages],
        }
        try:
            return self._exchange(json.dumps(body).encode(), tick)
        except _Refused as error:
            if error.status == 404:
                raise ModelError(
                    t(
                        f"مدل {self.name} در Ollama نصب نیست. اجرا کنید: ollama pull {self.name}",
                        f"The model {self.name} is not installed. Run: ollama pull {self.name}",
                    )
                ) from None
            raise ModelError(t("Ollama هنگام پاسخ خطا داد.", "Ollama returned an error.")) from None
        except TimeoutError:
            raise ModelError(
                t("پاسخ مدل محلی بیش از حد طول کشید.", "The local model took too long to answer.")
            ) from None
        except OSError:
            raise ModelError(_unreachable()) from None
        except (http.client.HTTPException, ValueError, KeyError, TypeError):
            raise ModelError(
                t("پاسخ Ollama قابل خواندن نبود.", "The reply from Ollama could not be read.")
            ) from None

    def _exchange(self, body: bytes, tick: Tick) -> str:
        """Read in a second thread, so that the caller can leave even while the model is silent.

        Closing the connection makes Ollama stop working on the answer.
        """
        address = urlsplit(self.url)
        kind = http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection
        connection = kind(address.hostname, address.port, timeout=CONNECT_SECONDS)
        connection.connect()
        line = connection.sock
        line.settimeout(self.timeout)
        pieces: queue.Queue = queue.Queue()

        def read() -> None:
            try:
                headers = {"Content-Type": "application/json"}
                connection.request("POST", f"{address.path}/api/chat", body, headers)
                reply = connection.getresponse()
                if reply.status != 200:
                    raise _Refused(reply.status)
                with reply:
                    for piece in reply:
                        pieces.put(json.loads(piece)["message"]["content"])
                pieces.put(None)
            except Exception as error:
                pieces.put(error)
            finally:
                connection.close()
                line.close()

        threading.Thread(target=read, daemon=True).start()
        deadline, text = time.monotonic() + self.timeout, ""
        try:
            while True:
                tick(bool(text))
                if time.monotonic() > deadline or len(text) > MAX_REPLY:
                    raise TimeoutError
                try:
                    piece = pieces.get(timeout=0.2)
                except queue.Empty:
                    continue
                if isinstance(piece, Exception):
                    raise piece
                if piece is None:
                    if not text:
                        raise ValueError("empty reply")
                    return text
                text += piece
        finally:
            with contextlib.suppress(OSError):
                line.shutdown(socket.SHUT_RDWR)  # wakes the reader, which then closes it


class _Refused(Exception):
    def __init__(self, status: int):
        super().__init__(status)
        self.status = status
