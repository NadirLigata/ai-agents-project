"""The memory store, exposed over MCP. TODO 4 and 5.

    python mcp_server.py            # serves on 8000
    PORT=8001 python mcp_server.py  # a second instance, same store

Targets MCP specification revision 2026-07-28. Every place this file relies
on that revision carries the date in a comment, because the protocol runs a
twelve month deprecation policy and a file without a date is a file nobody
can safely re-check.
"""

from __future__ import annotations

import asyncio
import os

from memory import MemoryStore

try:
    from mcp.server import MCPServer   # revision 2026-07-28. SDK v1 had FastMCP.
except ImportError as exc:             # noqa: BLE001
    raise SystemExit(
        "Could not import MCPServer from mcp.server.\n"
        "The stable v1 line has no MCPServer class, so an unpinned install\n"
        "resolves to something that cannot run this file. Install the pin:\n"
        "    pip install --pre 'mcp==2.0.0rc1'\n"
    ) from exc


app = MCPServer("memory-desk")


# --------------------------------------------------------------------------
# TODO 4. The memory tools, over the wire.
# --------------------------------------------------------------------------
#
# These are the same three methods you wrote in block 1. What is new is that
# the description is now an interface contract for a model that is not in
# this process, which is the same lesson as week 4's tool schemas one layer
# further out.
#
# The store is loaded per call rather than held in a module global. That
# looks wasteful and it is the point: two server instances share one file, so
# each call reads the current state rather than a copy it cached at startup.
# A server that caches the store in memory is a server with session state
# hiding inside it, whatever the protocol says.

# TODO 4. Wrap the three memory methods as MCP tools.
#
#   remember(subject, kind, fact) -> handle
#   recall(subject, query, k=3)   -> list of facts
#   forget(handle)                -> bool
#
# Two things that are not obvious.
#
# The docstring becomes the tool description that a model in another process
# reads, so it is prompt engineering rather than documentation. Say what the
# tool returns, when NOT to use it, and what an empty result means, exactly
# as in week 4.
#
# Load the store per call rather than holding it in a module global. That
# looks wasteful and it is the point: two instances share one file, so each
# call must read the current state. A server that caches the store at startup
# has session state hiding inside it, whatever the protocol says.


# --------------------------------------------------------------------------
# TODO 5. The handle, which is the week's central move.
# --------------------------------------------------------------------------
#
# open_case mints a name for a piece of ongoing state, and every later call
# takes that name as an ordinary argument.
#
# That is the lecture's claim made executable. The protocol carries no
# session, so the state cannot hide in the transport. It has to be somewhere
# the request can point at, and the request is written by the model, so the
# state becomes something the model can see and reason about.
#
# Compare the two shapes:
#
#   session-based   the server remembers who you are between calls
#   stateless       you say who you are, every time, in the call
#
# The second is more typing and it is the one that scales, because any
# request can land on any instance. 02_stateless.py measures that at the
# wire.

# TODO 5. open_case(subject) -> handle, and case_subject(handle) -> subject.
#
# The handle is the state. Later calls pass it as an ordinary argument
# instead of the server remembering who you are.
#
# Write the two tools, then answer this in DECISIONS.md: what would the
# server have had to hold between calls if there were no handle, and what
# would that cost you when a second instance appears behind a load balancer?


# --------------------------------------------------------------------------
# TODO 4. The memory tools, over the wire. (MCP revision 2026-07-28, SDK
# mcp==2.0.0rc1: tools are registered with @app.tool(), as in the smoke test.)
# --------------------------------------------------------------------------
# The store is loaded inside each call, never held in a module global, so two
# instances sharing one file always read current state.

@app.tool()
def remember(subject: str, kind: str, fact: str) -> str:
    """Store one fact about ONE resident and return its handle.

    Use this when the resident states something worth keeping across
    conversations (an address, a language preference). `kind` is a short
    single-valued slot such as "address" or "language": writing the same kind
    for the same subject REPLACES the older fact, so do not use one kind for
    several unrelated facts. Do NOT use this for anything that only matters
    in the current conversation. Returns a handle like "fact-1a2b3c4d5e6f"
    that forget() accepts.
    """
    return MemoryStore.load().write(subject, kind, fact)


@app.tool()
def recall(subject: str, query: str, k: int = 3) -> list[str]:
    """Return up to k remembered facts about ONE resident that match query.

    Use this before answering a question that may depend on something the
    resident told us earlier. Only facts about `subject` are ever returned,
    never another resident's. Matching is by shared words, so query with the
    words a fact would contain. An empty list means nothing matching is
    remembered for that subject. It does NOT mean the fact is false, so ask
    the resident rather than assuming. Facts older than the retention limit
    are no longer returned.
    """
    return MemoryStore.load().search(subject, query, k)


@app.tool()
def forget(handle: str) -> bool:
    """Permanently delete one remembered fact by its handle.

    Use this when a resident asks for a fact to be removed, with the handle
    that remember() returned. Returns true if the fact existed and is now
    deleted, false if the handle matched nothing (already deleted or wrong
    handle). This does NOT remove the fact from any conversation
    that already contains it.
    """
    return MemoryStore.load().forget(handle)


# --------------------------------------------------------------------------
# TODO 5. The handle, which is the week's central move.
# --------------------------------------------------------------------------
# Without a handle the server would have to remember, between calls, which
# resident this caller is working on. That is a session. With a second
# instance behind a load balancer the next request lands elsewhere, so you
# would need session affinity or a shared session store. The handle moves
# that state into an argument the model can see.

@app.tool()
def open_case(subject: str) -> str:
    """Open a case for one resident and return its handle ("case-...").

    Use this once at the start of ongoing work about a resident, then pass
    the returned handle to later calls instead of expecting the server to
    remember who you are. The server keeps nothing about you between calls.
    The handle is the only way back to this case.
    """
    return MemoryStore.load().open_case(subject)


@app.tool()
def case_subject(handle: str) -> str:
    """Return the resident a case handle belongs to.

    Use this to turn a handle from open_case back into the subject for
    remember() and recall(). Returns an empty string if the handle is
    unknown, which means the case does not exist here (wrong, mistyped or
    never opened), so do not guess a subject. Today anyone holding a handle
    can read it: there is no authorization check yet (week 12 homework).
    """
    return MemoryStore.load().subject_of(handle) or ""


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"MCP revision 2026-07-28, streamable HTTP, stateless")
    print(f"http://127.0.0.1:{port}/mcp")
    # stateless_http=True is the 2026-07-28 core: no initialize handshake,
    # no Mcp-Session-Id, every request self-describing. Leaving it off puts
    # the server back on the old session-based model, and 02_stateless.py
    # shows you the difference at the wire.
    asyncio.run(app.run_streamable_http_async(
        host="127.0.0.1", port=port, stateless_http=True))