"""Paragraph-aware chunking for retrieval.

Chunks never cut inside a paragraph unless a single paragraph exceeds
``HARD_MAX``; then it is split at sentence ends. Each chunk records the heading
path, the block ids it covers (for ``[[doc#^bid]]`` citations) and the page
range, so an answer can always point back to the exact place in the source.
"""
from __future__ import annotations

import re

TARGET = 500
HARD_MAX = 900
MIN_TAIL = 150
SENT = re.compile(r"(?<=[。！？；])(?![”’」』）)])|(?<=[。！？；][”’」』）)])")
TAG = re.compile(r"<[^>]+>")


def plain(text: str) -> str:
    """Text used for indexing: drop HTML (superscript note marks, tables)."""
    return re.sub(r"\s+", " ", TAG.sub("", text)).strip()


def _split_sentences(text: str, limit: int) -> list[str]:
    out, cur = [], ""
    for s in (x for x in SENT.split(text) if x):
        if cur and len(cur) + len(s) > limit:
            out.append(cur)
            cur = ""
        cur += s
    if cur:
        out.append(cur)
    return out


def chunk_document(doc: dict) -> list[dict]:
    chunks: list[dict] = []
    heading_path: list[str] = []

    def emit(kind: str, parts: list[dict]):
        if not parts:
            return
        text = "\n".join(plain(p["text"]) for p in parts)
        if not text.strip():
            return
        pages = [p.get("page") for p in parts if p.get("page")] + [p.get("page_end") for p in parts if p.get("page_end")]
        chunks.append({
            "kind": kind,
            "heading": " > ".join(heading_path),
            "block_ids": [p["bid"] for p in parts],
            "page_start": min(pages) if pages else None,
            "page_end": max(pages) if pages else None,
            "text": text,
        })

    if doc.get("abstract"):
        chunks.append({"kind": "abstract", "heading": "摘要", "block_ids": [], "page_start": None,
                       "page_end": None, "text": doc["abstract"]})

    body: list[dict] = []
    notes: list[dict] = []
    for b in doc["blocks"]:
        t = b["type"]
        if t == "heading":
            emit("body", body)
            body = []
            level = b.get("level", 2)
            depth = max(level - 2, 0)
            heading_path[:] = heading_path[:depth] + [plain(b["text"])]
            continue
        if t in ("footnote", "note", "reference"):
            notes.append(b)
            if sum(len(n["text"]) for n in notes) > HARD_MAX:
                emit("notes", notes)
                notes = []
            continue
        if t in ("image",) and not b["text"]:
            continue
        if t not in ("paragraph", "verse", "caption", "table", "image", "source_note"):
            continue
        text = plain(b["text"])
        if len(text) > HARD_MAX:
            emit("body", body)
            body = []
            for piece in _split_sentences(text, TARGET):
                emit("body", [dict(b, text=piece)])
            continue
        size = sum(len(plain(p["text"])) for p in body)
        if body and size + len(text) > HARD_MAX:
            emit("body", body)
            body = []
        body.append(b)
        if sum(len(plain(p["text"])) for p in body) >= TARGET:
            emit("body", body)
            body = []
    if body:
        tail = sum(len(plain(p["text"])) for p in body)
        last = chunks[-1] if chunks else None
        if last and last["kind"] == "body" and tail < MIN_TAIL and len(last["text"]) + tail <= HARD_MAX \
                and last["heading"] == " > ".join(heading_path):
            last["text"] += "\n" + "\n".join(plain(p["text"]) for p in body)
            last["block_ids"] += [p["bid"] for p in body]
            pages = [p.get("page") for p in body if p.get("page")]
            if pages:
                last["page_end"] = max([last["page_end"] or 0] + pages)
        else:
            emit("body", body)
    emit("notes", notes)
    for i, c in enumerate(chunks, 1):
        c["chunk_id"] = f"{doc['id']}#c{i:03d}"
        c["seq"] = i
    return chunks
