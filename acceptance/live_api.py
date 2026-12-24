"""Call a running API server over HTTP and record every request and reply.

Start the server first, then: python -m acceptance.live_api LOG [BASE_URL]
Uses development questions only.
"""

import http.client
import json
import sys
import time
from urllib.parse import urlsplit

DELETE = {"sql": "DELETE FROM orders"}
CALLS = (
    ("health", "GET", "/v1/health", None, {}, 200),
    ("schema", "GET", "/v1/schema", None, {}, 200),
    ("question", "POST", "/v1/questions", {"question": "چند سفارش مرجوع شده است؟"}, {}, 200),
    ("run it", "POST", "/v1/queries/run", "question", {}, 200),
    ("preview off", "PATCH", "/v1/settings", {"preview": False}, {}, 200),
    ("runs at once", "POST", "/v1/questions", {"question": "در هر شهر چند مشتری داریم؟"}, {}, 200),
    ("write request", "POST", "/v1/questions", {"question": "سفارش‌های رشت را حذف کن"}, {}, 200),
    ("vague request", "POST", "/v1/questions", {"question": "محصولات گران را فهرست کن"}, {}, 200),
    ("delete", "POST", "/v1/queries/run", DELETE, {}, 403),
    ("two statements", "POST", "/v1/queries/run", {"sql": "SELECT 1; DROP TABLE orders"}, {}, 403),
    ("hidden table", "POST", "/v1/queries/run", {"sql": "SELECT * FROM staff_accounts"}, {}, 403),
    ("foreign page", "GET", "/v1/schema", None, {"Origin": "http://evil.example"}, 403),
    ("foreign host", "GET", "/v1/schema", None, {"Host": "evil.example"}, 403),
    ("bad body", "POST", "/v1/questions", {"q": 1}, {}, 422),
    ("preview on", "PATCH", "/v1/settings", {"preview": True}, {}, 200),
)


def main() -> None:
    base = urlsplit(sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8790")
    replies, failures = {}, 0
    with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as log:
        for name, method, path, body, headers, expected in CALLS:
            if isinstance(body, str):  # run the SQL that an earlier call proposed
                body = {k: replies[body][k] for k in ("sql", "params")}
            connection = http.client.HTTPConnection(base.hostname, base.port, timeout=400)
            data = None if body is None else json.dumps(body).encode()
            sent = {"Content-Type": "application/json"} if data else {}
            started = time.monotonic()
            connection.request(method, path, data, sent | headers)
            reply = connection.getresponse()
            replies[name] = answer = json.loads(reply.read())
            if name == "health" and "checks" not in answer:
                sys.exit("Another program answers at this address, not Translate To SQL.")
            entry = {
                "call": name, "method": method, "path": path, "headers": headers, "body": body,
                "expected_status": expected, "status": reply.status,
                "seconds": round(time.monotonic() - started, 2), "reply": answer,
            }  # fmt: skip
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            failures += reply.status != expected
            brief = {k: answer[k] for k in ("kind", "sql", "params", "message", "result", "rows",
                                            "warnings", "status", "error") if answer.get(k)}  # fmt: skip
            print("PASS" if reply.status == expected else "FAIL", name, reply.status,
                  entry["seconds"], json.dumps(brief, ensure_ascii=False)[:330], flush=True)  # fmt: skip
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
