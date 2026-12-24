"""Answer a question as a stream of real stages, one JSON object per line."""

import asyncio
import contextvars
import json
import threading
from collections.abc import AsyncIterator, Callable


class Cancelled(Exception):
    """The caller left, so nobody needs the answer."""


async def stages(
    work: Callable[[Callable[[str], None]], dict], describe: Callable[[Exception], dict]
) -> AsyncIterator[bytes]:
    """Run `work(watch)` in a thread and yield each stage it reports, then its result.

    When the caller disconnects, the next report raises Cancelled inside the work, which
    closes the connection to the model and frees its place.
    """
    loop, events = asyncio.get_running_loop(), asyncio.Queue()
    left = threading.Event()
    last = ""

    def send(event: dict) -> None:
        if not left.is_set():
            loop.call_soon_threadsafe(events.put_nowait, event)

    def watch(stage: str) -> None:
        nonlocal last
        if left.is_set():
            raise Cancelled
        if stage != last:
            last = stage
            send({"stage": stage})

    def run() -> None:
        try:
            send({"stage": "done", "response": work(watch)})
        except Cancelled:
            pass
        except Exception as error:
            send({"stage": "error", **describe(error)})

    task = loop.run_in_executor(None, contextvars.copy_context().run, run)
    try:
        while True:
            event = await events.get()
            yield json.dumps(event, ensure_ascii=False).encode() + b"\n"
            if event["stage"] in ("done", "error"):
                await task
                return
    finally:
        left.set()
