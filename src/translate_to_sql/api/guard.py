"""Rules for every request, applied before any route sees it.

The API has no login: it serves the person at this computer. So it must be out of reach
for web pages open in their browser. A foreign page is stopped by its Origin; a page that
points its own domain at 127.0.0.1 (DNS rebinding) is stopped by its Host.
"""

import json
import logging

from translate_to_sql.language.locale import from_header, t, use

logger = logging.getLogger("translate_to_sql.api")

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
MAX_BODY = 100_000
HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"cache-control", b"no-store"),
    (b"content-security-policy", b"default-src 'self'; frame-ancestors 'none'; base-uri 'none'"),
]


def internal() -> str:
    return t("خطای داخلی رخ داد. دوباره تلاش کنید.", "Something went wrong inside. Try again.")


def error_body(code: str, message: str, details: list | None = None) -> dict:
    error = {"code": code, "message": message}
    return {"error": error | ({"details": details} if details else {})}


class Guard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        accepted = dict(scope["headers"]).get(b"accept-language", b"").decode("latin-1")
        with use(from_header(accepted)):
            await self._handle(scope, receive, send)

    async def _handle(self, scope, receive, send):
        started = False

        async def respond(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message = {**message, "headers": [*message["headers"], *HEADERS]}
            await send(message)

        async def refuse(status: int, code: str, text: str):
            logger.warning("request refused: %s", code)
            await _send(respond, status, error_body(code, text))

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host, origin = headers.get("host", ""), headers.get("origin")
        if host.rpartition(":")[0] not in LOCAL_HOSTS and host not in LOCAL_HOSTS:
            await refuse(403, "forbidden_host", t("این نشانی مجاز نیست. از 127.0.0.1 استفاده کنید.", "This address is not allowed. Use 127.0.0.1."))
            return
        if origin is not None and origin != f"{scope['scheme']}://{host}":
            await refuse(403, "forbidden_origin", t("درخواست از سایت دیگر پذیرفته نمی‌شود.", "Requests from other sites are not accepted."))
            return
        body = b""
        if scope["method"] in ("POST", "PUT", "PATCH"):
            while True:
                message = await receive()
                if message["type"] != "http.request":
                    return  # the caller left
                body += message.get("body", b"")
                if len(body) > MAX_BODY:
                    await refuse(413, "too_large", t("درخواست بیش از حد بزرگ است.", "The request is too large."))
                    return
                if not message.get("more_body"):
                    break
            if headers.get("content-type", "").partition(";")[0].strip() != "application/json":
                await refuse(415, "json_only", t("بدنهٔ درخواست باید application/json باشد.", "The body must be application/json."))
                return
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}

        try:
            await self.app(scope, replay, respond)
        except Exception as error:
            # The text of an unknown error may quote user data, so only its type is logged.
            logger.error("unexpected %s", type(error).__name__)
            if started:
                raise ConnectionError("The response was cut off by an error.") from None
            await _send(respond, 500, error_body("internal", internal()))


async def _send(send, status: int, body: dict) -> None:
    data = json.dumps(body, ensure_ascii=False).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(data)).encode()),
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": data})
