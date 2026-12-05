"""Render a unified document into the corpus Markdown file.

Paragraph-level blocks end with an Obsidian block id (``^b0012``) so wiki pages
can cite an exact paragraph as ``[[cnki-0001#^b0012]]`` and the web app can
anchor to it. Page boundaries are kept as ``<!-- p.N -->`` comments.
"""
from __future__ import annotations

import json

from .doc import body_chars


def _yaml_value(v):
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    if v is None or v == "":
        return '""'
    if isinstance(v, (int, float, bool)):
        return json.dumps(v)
    return json.dumps(str(v), ensure_ascii=False)


def citation(doc: dict, src: dict) -> str:
    """GB/T 7714-style reference string; falls back to the source note for excerpts."""
    m = doc.get("meta", {})
    if m.get("citation_override"):
        return m["citation_override"]
    authors = "，".join(doc.get("authors", [])[:3]) + ("，等" if len(doc.get("authors", [])) > 3 else "")
    title = doc["title"] + (f"——{doc['subtitle']}" if doc.get("subtitle") else "")
    if m.get("thesis"):
        s = f"{authors}. {title}[D]"
        if m.get("school"):
            s += f". {m['school']}"
        if m.get("year"):
            s += f"，{m['year']}"
        return (s + ".").lstrip(". ")
    if m.get("journal"):
        s = f"{authors}. {title}[J]. {m['journal']}"
        if m.get("year"):
            s += f"，{m['year']}"
            if m.get("volume"):
                s += f"，{m['volume']}"
            if m.get("issue"):
                s += f"（{m['issue']}）"
        if m.get("page_start"):
            s += f"：{m['page_start']}" + (f"-{m['page_end']}" if m.get("page_end") and m["page_end"] != m["page_start"] else "")
        return (s + ".").lstrip(". ")
    if doc.get("source_note"):
        return doc["source_note"]
    return (f"{authors}. {title}" if authors else title) + f"［{src['origin_name']}］."


def frontmatter(doc: dict, src: dict) -> str:
    m = doc.get("meta", {})
    fields = {
        "id": doc["id"],
        "type": "source-text",
        "title": doc["title"],
        "subtitle": doc.get("subtitle", ""),
        "authors": doc.get("authors", []),
        "origin": src["origin_name"],
        "raw_path": f"原始数据/{src['raw_path']}",
        "pages": int(src["pages"] or 0),
        "journal": m.get("journal", ""),
        "year": m.get("year", ""),
        "issue": m.get("issue", ""),
        "page_range": "-".join(x for x in (m.get("page_start", ""), m.get("page_end", "")) if x),
        "citation": citation(doc, src),
        "source_note": doc.get("source_note", ""),
        "keywords": doc.get("keywords", []),
        "char_count": body_chars(doc),
        "dedup_group": doc.get("dedup_group", ""),
        "canonical": doc.get("canonical", True),
        "alternates": doc.get("alternates", []),
        "quality": doc.get("quality", {}),
    }
    lines = ["---"] + [f"{k}: {_yaml_value(v)}" for k, v in fields.items()] + ["---", ""]
    return "\n".join(lines)


def render(doc: dict, src: dict) -> str:
    out = [frontmatter(doc, src), f"# {doc['title']}", ""]
    if doc.get("subtitle"):
        out += [f"**{doc['subtitle']}**", ""]
    byline = []
    if doc.get("authors"):
        byline.append("作者：" + "、".join(doc["authors"]))
    cite = citation(doc, src)
    if cite and cite != doc["title"]:
        byline.append("出处：" + cite)
    byline.append(f"来源：{src['origin_name']}")
    out += ["> " + "　|　".join(byline), ""]
    if doc.get("abstract"):
        out += ["## 摘要", "", doc["abstract"], ""]
    if doc.get("keywords"):
        out += ["**关键词**：" + "；".join(doc["keywords"]), ""]

    page = None
    for b in doc["blocks"]:
        if b.get("page") and b["page"] != page:
            page = b["page"]
            out += [f"<!-- p.{page} -->", ""]
        t, text, bid = b["type"], b["text"].strip(), b["bid"]
        if t == "heading":
            level = min(max(b.get("level", 2), 2), 4)
            out += [f"{'#' * level} {text}", ""]
        elif t == "image":
            cap = text or b.get("caption", "")
            out += [f"![{cap}]({b.get('asset', '')}) ^{bid}", ""]
        elif t == "caption":
            out += [f"*{text}* ^{bid}", ""]
        elif t == "table":
            out += [text, "", f"^{bid}", ""]
        elif t in ("note", "footnote"):
            out += [f"<small>{text}</small> ^{bid}", ""]
        elif t == "reference":
            out += [f"- {text} ^{bid}", ""]
        elif t == "byline":
            out += [f"<small>{text}</small> ^{bid}", ""]
        elif t == "source_note":
            out += [f"*{text}* ^{bid}", ""]
        elif t == "verse":
            out += ["　　" + text.replace("\n", "  \n　　") + f" ^{bid}", ""]
        else:
            out += [f"{text} ^{bid}", ""]
    return "\n".join(out).rstrip() + "\n"
