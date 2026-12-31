"""Document chunking. Splits on message boundaries first, then paragraphs/sentences, with overlap.

Every chunk keeps the parent document's identifiers and metadata so results trace back to the source.
"""
from __future__ import annotations

import re

from app.integrations.gmail.normalizer import MESSAGE_SEP
from app.models.document import Chunk, NormalizedDocument

_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _hard_split(text: str, size: int) -> list[str]:
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE.split(text):
        while len(sentence) > size:  # very long unbroken text
            if current:
                pieces.append(current); current = ""
            pieces.append(sentence[:size]); sentence = sentence[size:]
        if len(current) + len(sentence) + 1 > size and current:
            pieces.append(current); current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def _units(text: str, size: int) -> list[str]:
    units: list[str] = []
    for block in text.split(MESSAGE_SEP):
        for para in re.split(r"\n{2,}", block):
            para = para.strip()
            if not para:
                continue
            units.extend([para] if len(para) <= size else _hard_split(para, size))
    return units


def split_text(text: str, size: int = 1000, overlap: int = 150) -> list[str]:
    if size <= 0:
        raise ValueError("chunk size must be positive")
    overlap = max(0, min(overlap, size // 2))
    chunks: list[str] = []
    current = ""
    for unit in _units(text, size):
        if current and len(current) + len(unit) + 2 > size:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            if tail and " " in tail:  # start the overlap on a word boundary
                tail = tail.split(" ", 1)[1]
            current = f"{tail}\n\n{unit}".strip() if tail else unit
        else:
            current = f"{current}\n\n{unit}" if current else unit
    if current:
        chunks.append(current)
    return chunks


def embedding_text(chunk: Chunk) -> str:
    """Text actually embedded: chunk text with a contextual header (source, type, title)."""
    return f"[{chunk.source}/{chunk.doc_type}] {chunk.title}\n{chunk.text}"


def chunk_document(doc: NormalizedDocument, size: int = 1000, overlap: int = 150) -> list[Chunk]:
    texts = split_text(doc.content, size, overlap) or [doc.title]
    return [
        Chunk(
            chunk_id=Chunk.make_id(doc.doc_id, i), doc_id=doc.doc_id, index=i, total=len(texts),
            text=t,
            source=doc.source, doc_type=doc.doc_type, title=doc.title, timestamp=doc.timestamp, url=doc.url,
            metadata={k: v for k, v in doc.metadata.items() if isinstance(v, (str, int, float, bool, list)) and k != "contributors"},
        )
        for i, t in enumerate(texts)
    ]
