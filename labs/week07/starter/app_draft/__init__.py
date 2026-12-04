"""Draft of the week 7 wiring, parked here until the app skeleton arrives.

The app/ skeleton is handed out in week 8. This folder holds the tested
version of the wiring so it can be ported into that skeleton instead of
being rewritten: memory.py's MemoryStore.search (dense retrieval over the
subject's facts plus the corpus, same signature), with chunking.py,
corpus_loader.py and retrieval.py using relative imports, and run.py.

Not runnable from here as-is: corpus_loader.CORPUS expects the corpus one
level above the package, which is the repo root once this becomes app/.
It was run from the repo root as `python -m app.run` on 2026-12-04.
"""
