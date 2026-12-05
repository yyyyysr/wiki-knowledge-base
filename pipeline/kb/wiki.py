"""Read the LLM-maintained wiki (wiki/**/*.md) and derive machine-readable views.

- load_pages():   frontmatter + body + outgoing [[links]] for every page
- count_mentions(): where each entity (title + aliases) occurs in the corpus chunks
- export():       JSON for the web app (pages, graph, timeline, people, books, ...)
"""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict
from pathlib import Path

import yaml

from .config import WIKI

LINK = re.compile(r"\[\[([^\]|#\\]+)(?:#(\^?[^\]|\\]+))?(?:\\?\|([^\]]+))?\]\]")
ENTITY_TYPES = {"person", "book", "work", "place", "org", "event", "concept"}
SKIP_FILES = {"AGENTS.md", "log.md"}


def _plain(v):
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return v


def split_frontmatter(text: str) -> tuple[dict, str]:
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            fm = _plain(yaml.safe_load(text[3:end]) or {})
            return fm, text[end + 4:].lstrip("\n")
    return {}, text


def load_pages(root: Path = WIKI) -> list[dict]:
    pages = []
    if not root.exists():
        return pages
    for p in sorted(root.rglob("*.md")):
        if p.name in SKIP_FILES or "templates" in p.parts:
            continue
        fm, body = split_frontmatter(p.read_text(encoding="utf-8"))
        links = [{"target": m.group(1).strip(), "anchor": (m.group(2) or "").strip(), "label": (m.group(3) or "").strip()}
                 for m in LINK.finditer(body)]
        for key in ("related", "participants", "books", "places", "people", "works"):
            for v in fm.get(key) or []:
                if isinstance(v, str):
                    for m in LINK.finditer(v):
                        links.append({"target": m.group(1).strip(), "anchor": "", "label": key})
        aliases = fm.get("aliases") or []
        if isinstance(aliases, str):
            aliases = [aliases]
        pages.append({
            "id": p.stem, "path": p.relative_to(root.parent).as_posix(), "type": fm.get("type", "page"),
            "title": fm.get("title", p.stem), "aliases": [str(a) for a in aliases],
            "summary": fm.get("summary", ""), "fm": fm, "body": body, "links": links,
        })
    return pages


def count_mentions(pages: list[dict], chunks: list[dict], fold) -> list[tuple]:
    """Return (entity_id, doc_id, chunk_id, alias, count) rows."""
    alias_to_entity = {}
    for pg in pages:
        if pg["type"] not in ENTITY_TYPES:
            continue
        names = [pg["title"], *pg["aliases"], *(pg["fm"].get("mention_aliases") or [])]
        blocked = set(pg["fm"].get("ambiguous_aliases") or [])
        for n in names:
            n = fold(str(n)).strip()
            if len(n) >= 2 and n not in blocked:
                alias_to_entity.setdefault(n, pg["id"])
    if not alias_to_entity:
        return []
    pattern = re.compile("|".join(re.escape(a) for a in sorted(alias_to_entity, key=len, reverse=True)))
    rows = []
    for c in chunks:
        counts = defaultdict(lambda: defaultdict(int))
        for m in pattern.finditer(fold(c["text"])):
            counts[alias_to_entity[m.group(0)]][m.group(0)] += 1
        for ent, per_alias in counts.items():
            for alias, n in per_alias.items():
                rows.append((ent, c["doc_id"], c["chunk_id"], alias, n))
    return rows


def _links_to(pages, ids):
    return [l for l in pages if l]


def export(pages: list[dict], mentions: list[tuple], out: Path) -> None:
    wdir = out / "wiki"
    wdir.mkdir(parents=True, exist_ok=True)
    ids = {p["id"] for p in pages}
    by_type = defaultdict(list)
    for p in pages:
        by_type[p["type"]].append(p)

    mention_docs = defaultdict(lambda: defaultdict(int))
    for ent, doc, _chunk, _alias, n in mentions:
        mention_docs[ent][doc] += n

    backlinks = defaultdict(set)
    for p in pages:
        for l in p["links"]:
            if l["target"] in ids and l["target"] != p["id"]:
                backlinks[l["target"]].add(p["id"])

    page_json = []
    for p in pages:
        docs = mention_docs.get(p["id"], {})
        page_json.append({
            "id": p["id"], "type": p["type"], "title": p["title"], "aliases": p["aliases"],
            "summary": p["summary"], "path": p["path"], "frontmatter": p["fm"], "body": p["body"],
            "links": sorted({l["target"] for l in p["links"] if l["target"] in ids}),
            "source_refs": sorted({l["target"] for l in p["links"] if l["target"] not in ids}),
            "backlinks": sorted(backlinks.get(p["id"], [])),
            "mentioned_in": sorted(docs.items(), key=lambda kv: -kv[1])[:50],
            "mention_total": sum(docs.values()), "mention_doc_count": len(docs),
        })
    (wdir / "pages.json").write_text(json.dumps(page_json, ensure_ascii=False, indent=1), encoding="utf-8")

    nodes = [{"id": p["id"], "type": p["type"], "title": p["title"], "summary": p["summary"],
              "degree": len(backlinks.get(p["id"], ())), "mentions": sum(mention_docs.get(p["id"], {}).values())}
             for p in pages if p["type"] in ENTITY_TYPES]
    node_ids = {n["id"] for n in nodes}
    edges = {}
    for p in pages:
        if p["id"] not in node_ids:
            continue
        for rel in p["fm"].get("relations") or []:
            if isinstance(rel, dict) and rel.get("target"):
                tgt = LINK.sub(lambda m: m.group(1), str(rel["target"])).strip()
                if tgt in node_ids:
                    edges[(p["id"], tgt, rel.get("type", ""))] = {
                        "source": p["id"], "target": tgt, "type": rel.get("type", ""),
                        "label": rel.get("label", ""), "date": str(rel.get("date", "")),
                        "evidence": rel.get("evidence", []), "kind": "relation"}
        for l in p["links"]:
            if l["target"] in node_ids and l["target"] != p["id"]:
                edges.setdefault((p["id"], l["target"], "link"), {
                    "source": p["id"], "target": l["target"], "type": "link", "kind": "link"})
    (wdir / "graph.json").write_text(json.dumps({"nodes": nodes, "edges": list(edges.values())},
                                                ensure_ascii=False, indent=1), encoding="utf-8")

    timeline = []
    for p in by_type.get("event", []) + [s for s in by_type.get("story", []) if s["fm"].get("date")]:
        fm = p["fm"]
        timeline.append({
            "id": p["id"], "kind": p["type"], "title": p["title"], "date": str(fm.get("date", "")),
            "date_end": str(fm.get("date_end", "") or ""), "date_precision": fm.get("date_precision", ""),
            "themes": fm.get("themes", []), "summary": p["summary"],
            "evidence_level": fm.get("evidence_level", ""), "story": fm.get("story", ""),
            "participants": fm.get("participants", []), "books": fm.get("books", []),
            "places": fm.get("places", []), "disputed": bool(fm.get("disputed")),
        })
    timeline.sort(key=lambda e: e["date"])
    (wdir / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=1), encoding="utf-8")
    plural = {"person": "people", "story": "stories"}
    for t in ("person", "book", "work", "place", "org", "concept", "story", "case"):
        items = [{"id": p["id"], "title": p["title"], "aliases": p["aliases"], "summary": p["summary"],
                  **{k: v for k, v in p["fm"].items() if k not in ("id", "title", "aliases", "summary")}}
                 for p in by_type.get(t, [])]
        if items:
            (wdir / f"{plural.get(t, t + 's')}.json").write_text(json.dumps(items, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
