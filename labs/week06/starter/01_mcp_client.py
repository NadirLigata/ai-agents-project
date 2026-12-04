"""Block 2, first half: call the memory tools over MCP. TODO 6.

    python mcp_server.py &          # in one terminal
    PORT=8001 python mcp_server.py & # and a second instance
    python 01_mcp_client.py

Three things happen here and the third is the one to watch.
"""

from __future__ import annotations

import asyncio
import json

from mcp.client import Client

SUBJECT = "A. Muller"


def text_of(result) -> str:
    content = getattr(result, "content", result)
    if isinstance(content, list) and content:
        return getattr(content[0], "text", str(content[0]))
    return str(content)


async def call(port: int, tool: str, **args):
    async with Client(f"http://127.0.0.1:{port}/mcp") as client:
        return await client.call_tool(tool, args)


async def main() -> int:
    """TODO 6. Three steps, and the third has a warning attached.

    1. Connect to :8000 and print the tool catalog. Seeing it arrive over
       HTTP is what makes the boundary real: these tools are not in this
       process.

    2. Call open_case and then remember on :8000. Watch
       artifacts/memory_store.json change while it runs.

    3. Redeem the SAME handle on :8001, the second instance, and recall from
       it.

    The warning: step 3 on its own does not prove the protocol is stateless.
    It would work under the old session-based protocol too, because each
    call opens its own connection and the state is on disk. It shows that a
    file is a file. 02_stateless.py is the demonstration that actually
    distinguishes the two, and it is the next thing you run.
    """
    # MCP revision 2026-07-28, SDK mcp==2.0.0rc1: one Client object, no
    # initialize handshake, no session id.

    # 1. The catalog, discovered over HTTP from the server on :8000.
    async with Client("http://127.0.0.1:8000/mcp") as client:
        tools = await client.list_tools()
    print("catalog on :8000")
    for tool in tools.tools:
        print(f"  {tool.name}")

    # 2. Mint a handle and write a fact on :8000. Watch
    #    artifacts/memory_store.json change while this runs.
    case = json.loads(text_of(await call(8000, "open_case", subject=SUBJECT)))
    handle, key = case["handle"], case["key"]
    fact_handle = text_of(await call(
        8000, "remember", subject=SUBJECT, kind="language",
        fact="prefers German for letters"))
    print(f"\nopen_case on :8000  -> {handle} (key returned once)")
    print(f"remember on :8000   -> {fact_handle}")

    # 3. Redeem the SAME handle on the second instance, :8001.
    #    This does NOT prove statelessness: the state is a file on disk and
    #    each call opens its own connection, so it would also work under the
    #    old session-based protocol. 02_stateless.py is the real proof.
    subject = text_of(await call(8001, "case_subject", handle=handle, key=key))
    recalled = await call(8001, "recall", subject=subject, query="language")
    print(f"case_subject on :8001 -> {subject!r}")
    print(f"recall on :8001       -> {text_of(recalled)!r}")

    # 4. Homework: the handle alone is not enough. A wrong key is refused.
    stolen = text_of(await call(8001, "case_subject", handle=handle,
                                key="guessed-key"))
    print(f"case_subject, wrong key -> {stolen!r}")
    return 0 if (subject == SUBJECT and "German" in text_of(recalled)
                 and stolen == "") else 1

if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))