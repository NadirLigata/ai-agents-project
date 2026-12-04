"""Stage: memory (week 6), with week 7's dense retrieval behind `search`.

Copied from labs/week06/starter/memory.py (including the handle key check);
the body of `search` is week 7's, signature unchanged.

Two things live here and they are easy to confuse.

**Memory** is what the agent remembers about a resident across runs: facts,
written once and searched later. It is a store.

**A handle** is a name for a piece of state that the agent carries in its own
messages. It is not memory, it is an address. `open_case` mints one, and
every later call passes it back as an ordinary argument.

The distinction is the whole week. Block 2 shows why: when the protocol stops
carrying state for you, the state does not vanish, it becomes an argument
with a name the model can see.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field
from pathlib import Path

# MEMORY_STORE lets two server instances, or a test, point at a chosen file.
DEFAULT_PATH = Path(os.environ.get("MEMORY_STORE", "artifacts/memory_store.json"))

# Retention policy (DECISIONS.md entry 2): a fact lives 180 days, then it is
# treated as gone. Declared here so the policy is code rather than an
# unstated default. Set to None to keep everything forever, deliberately.
RETENTION_DAYS: int | None = 180

_WORD = re.compile(r"[a-z0-9]+")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


# The corpus index is built once per process and reused. Unlike the week 6
# store, this is safe to cache: the corpus is read-only, so a cached copy
# cannot drift from the truth the way a cached copy of the fact store could.
# Settings chosen in DECISIONS.md, week 7: dense, 600 characters, overlap 80.
CHUNK_SIZE, CHUNK_OVERLAP = 600, 80
_INDEX = None


def _superseded_doc_ids() -> set[str]:
    """Documents whose front matter says `status: superseded`.

    Found in week 7: RB-VIGNETTE-2024 came back at rank 4 for an address
    question. An out-of-date page is the one thing a help desk must never
    quote, so it is kept out of the index here rather than left for the
    model to notice. The lab keeps it, because measuring it is the lesson.
    """
    from .corpus_loader import CORPUS
    out = set()
    for path in CORPUS.glob("*.md"):
        head = path.read_text(encoding="utf-8").split("---", 2)
        if len(head) < 3:
            continue
        meta = dict(line.split(":", 1) for line in head[1].splitlines()
                    if ":" in line)
        meta = {k.strip(): v.strip() for k, v in meta.items()}
        if meta.get("status") == "superseded":
            out.add(meta.get("doc_id", path.stem))
    return out


def _corpus_index():
    global _INDEX
    if _INDEX is None:
        from .chunking import load_chunks
        from .retrieval import DenseIndex
        old = _superseded_doc_ids()
        chunks = [c for c in load_chunks(CHUNK_SIZE, CHUNK_OVERLAP)
                  if c.doc_id not in old]
        _INDEX = DenseIndex(chunks,
                            name=f"app_s{CHUNK_SIZE}_o{CHUNK_OVERLAP}")
    return _INDEX


def _tokens(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


@dataclass
class Fact:
    subject: str
    kind: str
    text: str
    handle: str
    written_at: str


@dataclass
class MemoryStore:
    """A file-backed store. Deliberately not a database and not a vector store.

    Week 7 replaces `search` with real retrieval over embeddings. Keep the
    keyword version behind this one method and next week costs you ten lines
    instead of a refactor.
    """

    path: Path = DEFAULT_PATH
    facts: list[Fact] = field(default_factory=list)
    # handle -> {"subject": ..., "key_hash": ...}. Only a hash of the case
    # key is stored, so reading the file does not hand out working keys.
    cases: dict[str, dict[str, str]] = field(default_factory=dict)

    # ----------------------------------------------------------------
    # TODO 1. Writing, and the handle it returns.
    # ----------------------------------------------------------------

    def write(self, subject: str, kind: str, text: str) -> str:
        """TODO 1. Append one fact and return a handle for it.

        Three decisions here, and all three go in DECISIONS.md with a reason.

        What does a handle look like? A sequential `fact-0007` tells anyone
        who sees it how many facts exist and lets them guess `fact-0006`,
        which is a read of somebody else's data. Week 12 attacks exactly
        this.

        What happens when a new fact contradicts an older one? Keeping both
        means `recall` can return two contradictory facts and something has
        to cope. Overwriting means losing what changed and when. Pick one.

        How long does a record live? Nothing here expires, which is a choice
        and the wrong one for a real service holding residents' data. If you
        keep it, say so rather than leaving it unsaid.
        """
        # Handle: random, 48 bits, no counter. Knowing one tells you nothing
        # about how many facts exist and does not let you guess another.
        handle = f"fact-{secrets.token_hex(6)}"

        # Conflict policy: OVERWRITE per (subject, kind). `kind` is a
        # single-valued slot ("address", "language"), so a newer fact in the
        # same slot replaces the older one instead of leaving two
        # contradictory facts for `search` to return into the prompt.
        # Cost: the old value and when it changed are lost.
        self.facts = [f for f in self.facts
                      if not (f.subject == subject and f.kind == kind)]
        self.facts.append(Fact(subject=subject, kind=kind, text=text,
                               handle=handle,
                               written_at=_now().isoformat(timespec="seconds")))
        self.save()
        return handle

    # ----------------------------------------------------------------
    # TODO 2. Searching, and what k costs.
    # ----------------------------------------------------------------

    def search(self, subject: str, query: str, k: int = 3) -> list[str]:
        """TODO 2. Return at most k remembered facts about ONE subject.

        Scope to the subject BEFORE you score anything. That is not an
        optimization, it is the boundary that stops one resident's memory
        leaking into another's conversation, and it belongs here rather than
        in a sentence asking the model not to do it.

        Keyword overlap is fine. Week 7 replaces the body of this method
        with embeddings and the signature does not change, so keep the
        matching inside this one method.

        Then answer, at the checkpoint: what does k cost you in tokens per
        call, and what happens when the store holds four hundred facts?
        """
        if k <= 0:
            return []
        # The boundary: scope to ONE subject (and drop expired records)
        # before anything is scored. Another resident's facts never enter
        # the scoring loop, so they cannot come back however the query is
        # worded.
        pool = [f for f in self.facts
                if f.subject == subject and not self._expired(f)]
        # Week 7: the keyword body is replaced by dense retrieval
        # (nomic-embed-text, cosine), and the signature is unchanged.
        #
        # Two pools are ranked together by cosine distance:
        #   - this subject's remembered facts (the pool above, so the subject
        #     boundary still holds before anything is scored), and
        #   - the commune corpus, chunked at 600/80 (DECISIONS.md week 7).
        #     The corpus is public and the same for every resident, so it
        #     needs no subject scope.
        # Each hit is labelled with where it came from.
        from .retrieval import embed

        query_vec = embed([query])[0]
        hits: list[tuple[float, str]] = []

        index = _corpus_index()
        result = index.collection.query(query_embeddings=[query_vec],
                                        n_results=min(k, len(index.by_id)))
        for cid, dist in zip(result["ids"][0], result["distances"][0]):
            chunk = index.by_id[cid]
            hits.append((dist, f"[{chunk.section_key}] {chunk.text}"))

        if pool:
            vecs = embed([f"{f.kind} {f.text}" for f in pool])
            for f, vec in zip(pool, vecs):
                hits.append((1.0 - _cosine(query_vec, vec),
                             f"[memory:{f.kind}] {f.text}"))

        hits.sort(key=lambda pair: pair[0])
        return [text for _, text in hits[:k]]

    @staticmethod
    def _expired(fact: Fact) -> bool:
        if RETENTION_DAYS is None:
            return False
        written = datetime.fromisoformat(fact.written_at)
        return _now() - written > timedelta(days=RETENTION_DAYS)

    # ----------------------------------------------------------------
    # TODO 3. Forgetting, which is not optional.
    # ----------------------------------------------------------------

    def forget(self, handle: str) -> bool:
        """TODO 3. Hard delete by handle. Return whether it existed.

        Not optional. A store that can only be written to is not a store you
        can operate, and "we keep everything forever" is an answer with a
        legal department attached to it.

        One line in DECISIONS.md about what this does NOT reach: anything
        already copied into a running conversation's messages. Deleting the
        fact does not un-say it.
        """
        before = len(self.facts)
        self.facts = [f for f in self.facts if f.handle != handle]
        existed = len(self.facts) < before
        if existed:
            self.save()
        return existed

    # ----------------------------------------------------------------
    # The handle, which is block 2's subject
    # ----------------------------------------------------------------

    def open_case(self, subject: str) -> tuple[str, str]:
        """Mint a handle for a piece of ongoing state, plus a secret key.

        Homework: an authorization check on the handle. The handle is an
        identifier and gets copied into prompts, logs and traces, so holding
        it must not be enough to read the case. The key is the credential:
        it is returned once, only its SHA-256 is stored, and every read has
        to present it. This is still a bearer secret (whoever holds handle
        AND key gets in); tying it to an authenticated caller is week 12.
        """
        handle = f"case-{secrets.token_hex(6)}"
        key = secrets.token_urlsafe(16)
        self.cases[handle] = {"subject": subject, "key_hash": _hash_key(key)}
        self.save()
        return handle, key

    def subject_of(self, handle: str, key: str) -> str | None:
        """The subject of a case, or None if the handle or key is wrong.

        Fails closed: an unknown handle, a wrong key, and a legacy case with
        no key all look the same to the caller, so a refusal does not reveal
        whether the handle exists.
        """
        case = self.cases.get(handle)
        if not isinstance(case, dict) or "key_hash" not in case:
            return None
        if not hmac.compare_digest(case["key_hash"], _hash_key(key)):
            return None
        return case["subject"]

    # ----------------------------------------------------------------
    # Persistence
    # ----------------------------------------------------------------

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "facts": [vars(f) for f in self.facts],
            "cases": self.cases,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> "MemoryStore":
        store = cls(path=path)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            store.facts = [Fact(**f) for f in data.get("facts", [])]
            store.cases = data.get("cases", {})
        return store