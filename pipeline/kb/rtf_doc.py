"""Turn an RTF file into the unified document model."""
from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher

from .doc import (
    ABSTRACT, AUTHOR_LINE, CIRCLED, CLASS_LINE, KEYWORDS, NAME_ONLY, NOTE_HEAD, REF_HEAD,
    SOURCE_NOTE, number_blocks, split_authors, split_keywords,
)
from .rtf import read_rtf
from .textclean import HEADING, normalize, reflow, tidy_line

CITATION_LIKE = re.compile(r"出版社|书局|书社|报|杂志|期刊|\d{4}\.\d{2}")
CITED_AUTHOR = re.compile(r"^(?:摘自[：:]?)?\s*([^,，;；]{2,40}?)(著|编著|主编|编|撰|辑|整理|选注|作)[,，;；]")
INLINE_AUTHOR = re.compile(r"作者[：:]\s*([\u4e00-\u9fff·]{2,4})")

def _norm(s: str) -> str:
    return re.sub(r"[\W_]", "", s)


def _cut_after(text: str, n_norm: int) -> int:
    """Index in ``text`` just after its first ``n_norm`` word characters."""
    seen = 0
    for i, ch in enumerate(text):
        if not re.match(r"[\W_]", ch):
            seen += 1
            if seen == n_norm:
                return i + 1
    return len(text)


def _similar(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def build(sid: str, title_hint: str, raw: bytes) -> dict:
    lines = read_rtf(raw)
    weights = Counter()
    for l in lines:
        weights[l.size] += len(l.text.strip())
    body_size = weights.most_common(1)[0][0] if weights else 12.0
    hints = [bool(l.text.strip()) and (l.bold or l.size >= body_size + 2) for l in lines]
    paras = reflow([l.text for l in lines], hints)

    doc = {
        "id": sid, "title": title_hint, "subtitle": "", "authors": [], "abstract": "",
        "keywords": [], "source_note": "", "meta": {}, "blocks": [],
    }
    title_hint = re.sub(r"__+", "：", title_hint).replace(" ）", "）").strip()
    if paras:
        first = paras[0]["text"]
        hint = _norm(title_hint)
        cut = None
        m = re.search(r"\s*(?:摘自|选自|原载|作者[：:]|本文发表于)", first)
        if m and m.start() > 0:
            cut = m.start()
        elif _norm(first).startswith(hint) and len(_norm(first)) > len(hint) + 1:
            cut = _cut_after(first, len(hint))
            while cut < len(first) and first[cut] in "》”）」』)":
                cut += 1
        if cut:
            rest = first[cut:].strip()
            paras[0] = {"type": "heading", "text": first[:cut].strip(), "lines": 1}
            if CITATION_LIKE.search(rest) and not rest.startswith(("摘自", "选自", "原载", "作者")):
                rest = "摘自" + rest
            paras.insert(1, {"type": "paragraph", "text": rest, "lines": 1})
    i = 0
    if paras and _similar(paras[0]["text"], title_hint) > 0.6:
        t0 = paras[0]["text"]
        more_specific = _norm(t0) in _norm(title_hint) and len(_norm(title_hint)) > len(_norm(t0)) + 1
        doc["title"] = title_hint if (more_specific or len(t0) > 80) else t0
        i = 1
    doc["title"] = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff（])", "", doc["title"].replace(">>", "："))
    # Front matter: subtitle, author, abstract, keywords, classification lines.
    while i < len(paras) and i < 8:
        t = paras[i]["text"]
        if (m := AUTHOR_LINE.match(t)) and len(m.group(1)) <= 40:
            doc["authors"] = split_authors(m.group(1))
        elif NAME_ONLY.match(t) and not doc["authors"]:
            doc["authors"] = split_authors(t)
        elif t.startswith(doc["title"]) and NAME_ONLY.match(t[len(doc["title"]):].strip() or "x"):
            doc["authors"] = split_authors(t[len(doc["title"]):])
        elif m := ABSTRACT.match(t):
            doc["abstract"] = m.group(1)
        elif m := KEYWORDS.match(t):
            doc["keywords"] = split_keywords(m.group(1))
        elif CLASS_LINE.search(t) and len(t) < 200:
            doc["meta"]["classification"] = t
        elif i == 1 and paras[i]["type"] == "heading" and t.startswith(("——", "—", "－", "-")):
            doc["subtitle"] = t.lstrip("—－- ")
        elif i == 1 and paras[i].get("hinted") and len(t) < 40 and not HEADING.match(t):
            doc["subtitle"] = t
        else:
            break
        i += 1

    blocks = []
    mode = "body"
    for p in paras[i:]:
        t = p["text"]
        if m := SOURCE_NOTE.match(t):
            doc["source_note"] = doc["source_note"] or m.group(1).strip()
            blocks.append({"type": "source_note", "text": t})
            continue
        if REF_HEAD.match(t):
            mode = "reference" if "参考" in t else "note"
            blocks.append({"type": "heading", "level": 3, "text": t.strip("【】〔〕[]［］")})
            continue
        if NOTE_HEAD.match(t):
            mode = "note"
            blocks.append({"type": "heading", "level": 3, "text": t.strip("【】〔〕[]［］")})
            continue
        if t[:1] in CIRCLED or (mode == "reference" and t[:1] in "[［"):
            blocks.append({"type": "reference" if mode == "reference" else "note", "text": t})
            continue
        if p["type"] == "heading":
            mode = "body" if HEADING.match(t) else mode
            blocks.append({"type": "heading", "level": 2, "text": t})
            continue
        b = {"type": "note" if mode == "note" and len(t) < 300 else "paragraph", "text": t}
        if p.get("inferred"):
            b["inferred"] = True
        blocks.append(b)
    for b in blocks:
        b["page"] = None
    note = doc["source_note"]
    if note:
        doc["meta"]["citation"] = note
        if not doc["authors"]:
            if m := INLINE_AUTHOR.search(note):
                doc["authors"] = [m.group(1)]
            elif m := CITED_AUTHOR.match(note):
                doc["meta"]["cited_work_by"] = m.group(1)
                doc["meta"]["cited_role"] = m.group(2)
    doc["blocks"] = number_blocks(blocks)
    inferred = sum(1 for b in blocks if b.get("inferred"))
    doc["quality"] = {
        "extractor": "rtf-reflow",
        "text_layer": "rtf",
        "inferred_paragraphs": inferred,
    }
    return doc
