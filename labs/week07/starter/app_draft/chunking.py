"""Chunking. TODO 1.

One decision, two numbers, and they trade against each other. Smaller chunks
raise the chance that a retrieved passage is entirely on topic and lower the
chance that the whole answer is inside one of them. Larger chunks do the
reverse.

The thing that makes the trade measurable is that every chunk keeps its
doc_id and its section. The gold set names sections, the scorer resolves
sections to chunk ids at scoring time, and so the same gold set scores any
size you try. If chunks lost their section, changing the chunker would
invalidate the gold set and the sweep in block 3 would be impossible.
"""

from __future__ import annotations

from dataclasses import dataclass

from .corpus_loader import Section, load_sections


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    section: str
    text: str

    @property
    def key(self) -> tuple[str, str]:
        return (self.doc_id, self.section)

    @property
    def section_key(self) -> str:
        """DOC-ID::Section, the form goldset.resolve() compares against."""
        return f"{self.doc_id}::{self.section}"


def chunk_sections(sections: list[Section], size: int = 600,
                   overlap: int = 80) -> list[Chunk]:
    """TODO 1. Split each section into chunks, keeping its identity.

    Return a list of Chunk. Every chunk carries the doc_id and the section
    it came from, because the gold set names sections and the scorer
    resolves them at scoring time. Lose that and the chunk sweep in block 3
    becomes impossible.

    Two details that are easy to get wrong and expensive to debug.

    Prepend the section heading to the chunk text. A chunk that reads
    "Fees\nThe annual fee is 60 euros" embeds differently from one that
    reads "The annual fee is 60 euros", and the heading is often the only
    place the topic word appears. It is the cheapest retrieval improvement
    in this lab.

    The stride is `size - overlap`, not `size`. Get it wrong and you either
    drop text between chunks or repeat almost all of it, and both look fine
    until a number goes missing from the middle of a section.
    """
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("need size > 0 and 0 <= overlap < size")
    stride = size - overlap
    chunks: list[Chunk] = []
    for sec in sections:
        body = sec.text
        # Window over the body only, then prepend the heading to every
        # window, so the topic word travels with each piece of the section.
        starts = range(0, max(len(body) - overlap, 1), stride)
        for i, start in enumerate(starts):
            end = min(start + size, len(body))
            # Snap to word boundaries so no chunk starts or ends mid-word
            # ("nt is known..."). Start moves forward, end moves back, so a
            # chunk never exceeds `size`; the overlap absorbs the slack.
            if start > 0 and not body[start - 1].isspace():
                nxt = body.find(" ", start, end)
                start = nxt + 1 if nxt != -1 else start
            if end < len(body) and not body[end].isspace():
                cut = body.rfind(" ", start, end)
                end = cut if cut > start else end
            window = body[start:end].strip()
            if not window:
                continue
            chunks.append(Chunk(
                chunk_id=f"{sec.doc_id}::{sec.section}::{i}",
                doc_id=sec.doc_id, section=sec.section,
                text=f"{sec.section}\n{window}"))
    return chunks


def load_chunks(size: int = 600, overlap: int = 80) -> list[Chunk]:
    return chunk_sections(load_sections(), size=size, overlap=overlap)
