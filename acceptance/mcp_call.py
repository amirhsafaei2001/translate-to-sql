"""A small real MCP client for the command line, so that any agent can use the server.

python -m acceptance.mcp_call URL LOG tools
python -m acceptance.mcp_call URL LOG call TOOL < arguments.json
Every call and reply is appended to LOG.
"""

import asyncio
import json
import sys
import time

from mcp import Client


async def main() -> None:
    url, log, command, *rest = sys.argv[1:]
    async with Client(url) as client:
        if command == "tools":
            print(client.instructions)
            for tool in (await client.list_tools()).tools:
                print(f"\n## {tool.name}\n{tool.description}")
                print(json.dumps(tool.input_schema["properties"], ensure_ascii=False))
            return
        arguments = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
        started = time.monotonic()
        reply = await client.call_tool(rest[0], arguments)
        answer = reply.content[0].text if reply.is_error else reply.structured_content
        entry = {
            "tool": rest[0], "arguments": arguments, "is_error": reply.is_error,
            "seconds": round(time.monotonic() - started, 2), "answer": answer,
        }  # fmt: skip
        with open(log, "a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        print(json.dumps(answer, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
