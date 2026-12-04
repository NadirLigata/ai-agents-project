"""Take-home: the A2A-style channel, built rather than watched.

    python 05_a2a_channel.py

03_a2a.py answered every request synchronously, so "the task id is kept"
was a sentence: there was nothing to do with a kept id. Here the remote
agent runs tasks in the background and exposes their state, so the lifecycle
is real and a kept id can be chased later.

    GET  /.well-known/agent.json   the card: what this agent declares it can do
    POST /tasks                    submit {skill, message}; 202 + task id
    GET  /tasks/<id>               the task's current state
    POST /tasks/<id>/cancel        cancel a task that has not finished

States: submitted -> working -> completed | failed | canceled.

The client (A2AClient) never raises for something the remote agent did. Every
path ends in an Outcome with a status the caller has to handle:

    ok              completed with a text artifact
    not_delegated   the card declares no such skill; no request was sent
    failed          the remote agent ended in "failed"; caller decides fallback
    timed_out       our deadline passed; task id KEPT so resume() can chase it
    mismatch        completed, but the artifact has no text part
    canceled        the task was canceled
    unreachable     transport error; nothing is known about the task

A2A-STYLE, not a certified implementation. Standard library only, localhost.
"""

from __future__ import annotations

import json
import multiprocessing as mp
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8972
TERMINAL = {"completed", "failed", "canceled"}

# ==========================================================================
# The remote agent
# ==========================================================================

CARD = {
    "name": "translation-agent",
    "description": "Translates short administrative texts.",
    "url": f"http://127.0.0.1:{PORT}",
    "version": "1.1",
    "skills": [{
        "id": "translate",
        "name": "Translate a short text",
        "description": "Translates between French, German, and English.",
        "inputModes": ["text/plain"],
        "outputModes": ["text/plain"],
    }],
}

GLOSSARY = {
    "opening hours": "heures d'ouverture",
    "waste collection": "collecte des dechets",
}

# Task state lives in this process. That is server-side state, and it is the
# honest cost of long-running tasks: a second instance behind a load
# balancer would not know these ids. The fix is the same one as the MCP
# handle week: put the tasks in a shared store keyed by the id.
_tasks: dict[str, dict] = {}
_lock = threading.Lock()


def _set(task_id: str, **fields) -> None:
    with _lock:
        task = _tasks[task_id]
        if task["state"] in TERMINAL:      # a canceled task stays canceled
            return
        task.update(fields)


def _work(task_id: str, text: str) -> None:
    """The agent's actual work, in a background thread."""
    _set(task_id, state="working")
    if "SLOW" in text:
        time.sleep(3)
    if "FAIL" in text:
        _set(task_id, state="failed",
             error="the glossary does not cover this text")
    elif "EMPTY" in text:
        _set(task_id, state="completed",
             artifact={"parts": [{"data": {"x": 1}}]})
    else:
        translated = GLOSSARY.get(text.strip(), f"[fr] {text.strip()}")
        _set(task_id, state="completed",
             artifact={"parts": [{"text": translated}]})


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/.well-known/agent.json":
            return self._send(200, CARD)
        if self.path.startswith("/tasks/"):
            with _lock:
                task = _tasks.get(self.path.removeprefix("/tasks/"))
                task = dict(task) if task else None
            return self._send(200, task) if task else \
                self._send(404, {"error": "unknown task"})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        try:
            request = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"error": "body is not JSON"})

        if self.path == "/tasks":
            skill = request.get("skill")
            declared = {s["id"] for s in CARD["skills"]}
            if skill not in declared:
                # The server enforces its own card. A client that skipped the
                # card check still cannot get an undeclared skill run.
                return self._send(400, {"error": f"undeclared skill {skill!r}"})
            parts = request.get("message", {}).get("parts", [])
            text = next((p["text"] for p in parts if "text" in p), None)
            if text is None:
                return self._send(400, {"error": "message has no text part"})
            # Random, not sequential: task-0004 would let anyone guess and
            # read task-0003 (the same argument as the memory handle).
            task_id = f"task-{secrets.token_hex(6)}"
            with _lock:
                _tasks[task_id] = {"taskId": task_id, "state": "submitted"}
            threading.Thread(target=_work, args=(task_id, text),
                             daemon=True).start()
            return self._send(202, {"taskId": task_id, "state": "submitted"})

        if self.path.startswith("/tasks/") and self.path.endswith("/cancel"):
            task_id = self.path.removeprefix("/tasks/").removesuffix("/cancel")
            with _lock:
                task = _tasks.get(task_id)
                if task is None:
                    return self._send(404, {"error": "unknown task"})
                if task["state"] not in TERMINAL:
                    task["state"] = "canceled"
                snapshot = dict(task)
            return self._send(200, snapshot)

        self._send(404, {"error": "not found"})

    def _send(self, code: int, payload: dict):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(port: int = PORT) -> None:
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


# ==========================================================================
# The client
# ==========================================================================

@dataclass
class Outcome:
    status: str
    text: str | None = None
    task_id: str | None = None
    detail: str = ""


class A2AClient:
    def __init__(self, base_url: str, poll_every: float = 0.1):
        self.base_url = base_url.rstrip("/")
        self.poll_every = poll_every
        self._card: dict | None = None
        # Ids of tasks we stopped waiting for. Kept, not thrown away, because
        # the work may still finish and an abandoned id cannot be chased.
        self.pending: set[str] = set()

    # -- transport ---------------------------------------------------------

    def _http(self, method: str, path: str, body: dict | None = None,
              timeout: float = 5.0) -> tuple[int, dict]:
        request = urllib.request.Request(
            self.base_url + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    # -- the card ----------------------------------------------------------

    def card(self) -> dict:
        if self._card is None:
            _, self._card = self._http("GET", "/.well-known/agent.json")
        return self._card

    def skills(self) -> set[str]:
        return {s["id"] for s in self.card().get("skills", [])}

    # -- delegation --------------------------------------------------------

    def delegate(self, skill: str, text: str, timeout: float = 2.0) -> Outcome:
        try:
            # Decide from the card before any task is sent. Asking costs a
            # round trip; reading the card already in hand costs nothing.
            if skill not in self.skills():
                return Outcome("not_delegated",
                               detail=f"card declares no {skill!r} skill")
            code, body = self._http("POST", "/tasks", {
                "skill": skill, "message": {"parts": [{"text": text}]}})
            if code != 202:
                return Outcome("failed", detail=f"rejected ({code}): "
                               f"{body.get('error')}")
            return self._wait(body["taskId"], timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return Outcome("unreachable", detail=type(exc).__name__)

    def resume(self, task_id: str, timeout: float = 2.0) -> Outcome:
        """Chase a task we stopped waiting for. This is why the id is kept."""
        try:
            return self._wait(task_id, timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return Outcome("unreachable", task_id=task_id,
                           detail=type(exc).__name__)

    def cancel(self, task_id: str) -> Outcome:
        _, body = self._http("POST", f"/tasks/{task_id}/cancel")
        self.pending.discard(task_id)
        return Outcome(body.get("state", "unknown"), task_id=task_id)

    def _wait(self, task_id: str, timeout: float) -> Outcome:
        deadline = time.monotonic() + timeout
        while True:
            code, task = self._http("GET", f"/tasks/{task_id}")
            if code == 404:
                self.pending.discard(task_id)
                return Outcome("failed", task_id=task_id,
                               detail="remote agent does not know this task")
            if task["state"] in TERMINAL:
                self.pending.discard(task_id)
                return self._settle(task)
            if time.monotonic() >= deadline:
                self.pending.add(task_id)
                return Outcome("timed_out", task_id=task_id,
                               detail=f"still {task['state']} after "
                                      f"{timeout}s")
            time.sleep(self.poll_every)

    @staticmethod
    def _settle(task: dict) -> Outcome:
        task_id = task["taskId"]
        if task["state"] == "failed":
            return Outcome("failed", task_id=task_id,
                           detail=task.get("error", ""))
        if task["state"] == "canceled":
            return Outcome("canceled", task_id=task_id)
        parts = (task.get("artifact") or {}).get("parts", [])
        texts = [p["text"] for p in parts if isinstance(p.get("text"), str)]
        if not texts:
            # Report the mismatch. Stringifying the part would one day show
            # a resident a dict.
            return Outcome("mismatch", task_id=task_id,
                           detail=f"no text part in {parts}")
        return Outcome("ok", text=" ".join(texts), task_id=task_id)


# ==========================================================================
# The caller's policy, and the demonstration
# ==========================================================================

def translate_for_resident(client: A2AClient, text: str) -> tuple[str, bool]:
    """Returns (text to show, degraded?). Every outcome has a decision."""
    outcome = client.delegate("translate", text)
    if outcome.status == "ok":
        return outcome.text, False
    # failed, timed_out, mismatch, unreachable, not_delegated: fall back to
    # the local glossary and say so, rather than showing nothing or a dict.
    return GLOSSARY.get(text.strip(), text), True


def wait_for_port(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"agent on :{port} did not start")


def main() -> int:
    server = mp.Process(target=serve, daemon=True)
    server.start()
    wait_for_port(PORT)
    client = A2AClient(f"http://127.0.0.1:{PORT}")
    checks: dict[str, bool] = {}
    try:
        print(f"card: {client.card()['name']}, skills {sorted(client.skills())}")

        o = client.delegate("translate", "opening hours")
        print(f"\n1 delegated            -> {o}")
        checks["declared skill completes with a text artifact"] = \
            o.status == "ok" and o.text == "heures d'ouverture"

        o = client.delegate("summarize", "a long letter")
        print(f"2 undeclared skill     -> {o}")
        checks["undeclared skill is not sent"] = o.status == "not_delegated"
        code, body = client._http("POST", "/tasks", {
            "skill": "summarize", "message": {"parts": [{"text": "x"}]}})
        print(f"  (bypassing the card) -> {code} {body}")
        checks["server refuses an undeclared skill too"] = code == 400

        o = client.delegate("translate", "FAIL please")
        shown, degraded = translate_for_resident(client, "FAIL please")
        print(f"3 failed               -> {o}\n  policy -> {shown!r}, "
              f"degraded={degraded}")
        checks["failure is an outcome, and the fallback is marked degraded"] = \
            o.status == "failed" and degraded

        o = client.delegate("translate", "SLOW waste collection", timeout=1.0)
        print(f"4 timed out            -> {o}  pending={client.pending}")
        kept = o.task_id
        checks["timeout keeps the task id"] = \
            o.status == "timed_out" and kept in client.pending
        later = client.resume(kept, timeout=5.0)
        print(f"  resumed by id later  -> {later}")
        checks["kept id is chased to completion"] = \
            later.status == "ok" and kept not in client.pending

        o = client.delegate("translate", "SLOW opening hours", timeout=0.5)
        c = client.cancel(o.task_id)
        time.sleep(3.5)                     # let the worker finish anyway
        after = client.resume(o.task_id, timeout=0.5)
        print(f"5 canceled             -> {c}; after the work ends: {after}")
        checks["a canceled task stays canceled"] = after.status == "canceled"

        o = client.delegate("translate", "EMPTY please")
        print(f"6 non-text artifact    -> {o}")
        checks["artifact without a text part is a mismatch"] = \
            o.status == "mismatch"
    finally:
        server.terminate()

    o = client.delegate("translate", "opening hours")
    print(f"7 agent gone           -> {o}")
    checks["agent down is 'unreachable', not a crash"] = \
        o.status == "unreachable"

    print()
    for name, passed in checks.items():
        print(f"  [{'PASS' if passed else 'FAIL'}] {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    mp.set_start_method("spawn")
    raise SystemExit(main())
