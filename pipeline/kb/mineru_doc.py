"""Convert MinerU 4 output (``structured_content.json``) into the unified document model."""
from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from .config import ASSETS
from .doc import (
    ABSTRACT, AUTHOR_LINE, CIRCLED, CLASS_LINE, KEYWORDS, NAME_ONLY, REF_HEAD,
    SOURCE_NOTE, number_blocks, split_authors, split_keywords,
)
from .textclean import CLOSERS, HEADING, ITEM_START, TERMINAL, normalize, tidy_line

NOISE = [
    re.compile(r"万方数据"),
    re.compile(r"©\s*\d{4}-\d{4}\s*China Academic Journal Electronic Publishing House.*", re.I),
    re.compile(r"All rights reserved\.?\s*http://www\.cnki\.net", re.I),
    re.compile(r"^\s*https?://\S+\s*$"),
    re.compile(r"^\[Illegible\]$"),
]
UNIT_SPACE = re.compile(r"(?<=\d)\s+(?=[年月日卷期页號号册种行字岁届次])|(?<=[第])\s+(?=\d)")
SUP = re.compile(r"<sup>\s*[［\[]?\s*([^<\]］]{1,8}?)\s*[］\]]?\s*</sup>")
AUTHOR_AFFIL = re.compile(
    r"^[●■◆▲□○◇\s]*([\u4e00-\u9fff·]{2,4}(?:[\s，,、]+[\u4e00-\u9fff·]{2,4}){0,4})\s*[\d\*]*\s*[（(](.+)[）)]$")
AFFILIATION = re.compile(r"^[（(].*(?:大学|学院|图书馆|研究所|研究院|博物馆|博物院|出版社|中心|学校|馆|系).*[）)]$")
META_FOOT = re.compile(r"^(?:[［\[]?(?:收稿日期|作者简介|基金项目|修回日期)[］\]]?|\*?本文(?:系|为|是)|作者[:：]|通讯作者)")
EN_LINE = re.compile(r"^(?:Abstract|Key\s*words|Keywords|ABSTRACT|KEY\s*WORDS)\b", re.I)
ARTICLE_NO = re.compile(r"(\d{4}-\d{3}[\dX])\s*[（(](\d{4})[）)]\s*(\d{1,2})\s*-\s*(\d{3,4})\s*-\s*(\d{2})")
YEAR_ISSUE = re.compile(r"(\d{4})\s*年?\s*[·•．.\s]*第?\s*(\d{1,2})\s*期")
VOL_ISSUE = re.compile(r"第\s*(\d+)\s*卷\s*第\s*(\d+)\s*期")
PUA = re.compile(r"[\ue000-\uf8ff]")
DISCARD = {"header", "footer", "page_number", "aside_text"}


BYLINE_NOISE = re.compile(r"[*■●◆⊙★☆▲△□○◇◎•]+|\d+(?=[,，、\s]|$)")
NAME_AFFIL = re.compile(r"^([\u4e00-\u9fff·]{2,4})\s+(\S*(?:图书馆|圖書館|大学|大學|学院|學院|研究所|研究院|博物馆|博物院|出版社|中心)\S*)$")
AFFIL_WORD = re.compile(r"大学|大學|学院|學院|图书馆|圖書館|研究所|研究院|博物馆|博物院|\d{6}")
NOT_NAME_WORDS = re.compile(r"摘要|关键词|版权|声明|目录|前言|引言|参考|研究|文献|图书|纪念|专辑|小序|说明")


def _relaxed_names(line: str) -> list[str]:
    """Names in the byline right under the title: any surname, spaces inside names allowed."""
    if not line or len(line) > 40 or NOT_NAME_WORDS.search(line):
        return []
    parts = [re.sub(r"\s+", "", p) for p in re.split(r"[,，、;；]|\s{2,}", line) if p.strip()]
    if len(parts) == 1 and " " in line.strip():
        parts = [re.sub(r"\s+", "", line)]
    if parts and all(re.fullmatch(r"[\u4e00-\u9fff·]{2,4}", p) for p in parts):
        return parts
    return []


def _ends_terminal_text(t: str) -> bool:
    return t.rstrip("”’」』）)").endswith(("。", "！", "？", "；"))


def find_content_list(out_dir: Path) -> Path | None:
    p = out_dir / "structured_content.json"
    return p if p.exists() else None


def cjk_ratio(out_dir: Path) -> float:
    """Share of CJK characters in body text; a broken font mapping yields Latin-1 noise."""
    sc = json.loads((out_dir / "structured_content.json").read_text(encoding="utf-8"))
    text = "".join(_as_text(b.get("content")) for p in sc["pages"] for b in p["blocks"]
                   if b.get("type") in ("text", "paragraph_title", "doc_title"))
    letters = [c for c in text if not c.isspace() and not c.isdigit()]
    if len(letters) < 200:
        return 1.0
    cjk = sum(1 for c in letters if "\u3400" <= c <= "\u9fff" or "\uf900" <= c <= "\ufaff")
    return cjk / len(letters)


def _as_text(x) -> str:
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        return str(x.get("content") or x.get("text") or "")
    if isinstance(x, list):
        return "".join(_as_text(i) for i in x)
    return ""


def clean_text(text) -> str:
    text = normalize(_as_text(text))
    text = re.sub(r"\s*\$\s*\^\{?\s*([^}$]{1,8}?)\s*\}?\s*\$", r"<sup>\1</sup>", text)
    text = re.sub(r"\d(?: \d){2,}", lambda m: m.group(0).replace(" ", ""), text)
    text = re.sub(r"(?<=\d) (?=\d{1,3}[年月日])", "", text)
    for pat in NOISE:
        text = pat.sub("", text)
    text = SUP.sub(lambda m: f"<sup>[{m.group(1).strip()}]</sup>" if re.fullmatch(r"[0-9]+", m.group(1).strip()) else f"<sup>{m.group(1).strip()}</sup>", text)
    text = re.sub(r"\s*\n\s*", "", text)
    text = tidy_line(text)
    text = UNIT_SPACE.sub("", text)
    text = re.sub(r"(?<=[\u4e00-\u9fff》”）])\s*:\s*", "：", text)
    text = re.sub(r"\s+(?=<sup>)", "", text)
    return text


def _ends_open(text: str) -> bool:
    core = re.sub(r"(<sup>[^<]*</sup>)+$", "", text).rstrip(CLOSERS + " ")
    return bool(core) and core[-1] not in TERMINAL and core[-1] not in "：:"


def _similar(a: str, b: str) -> float:
    a, b = re.sub(r"\W", "", a), re.sub(r"\W", "", b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return min(len(a), len(b)) / max(len(a), len(b)) + 0.3
    return SequenceMatcher(None, a, b).ratio()


def _journal_meta(headers: list[str], footers: list[str], classification: str) -> dict:
    meta = {}
    if m := ARTICLE_NO.search(classification or ""):
        meta.update(issn=m.group(1), year=m.group(2), issue=str(int(m.group(3))),
                    page_start=str(int(m.group(4))), page_count=str(int(m.group(5))))
    texts = [t for t in headers + footers if t]
    for t in texts:
        if "year" not in meta and (m := YEAR_ISSUE.search(t)):
            meta.update(year=m.group(1), issue=str(int(m.group(2))))
        if "volume" not in meta and (m := VOL_ISSUE.search(t)):
            meta.update(volume=m.group(1), issue=meta.get("issue") or str(int(m.group(2))))
    names = Counter()
    for t in headers:
        lead = re.match(r"^([\u4e00-\u9fff《》（）()·]{3,20})", t.replace(" ", ""))
        if lead and not YEAR_ISSUE.search(lead.group(1)):
            names[lead.group(1).strip("《》")] += 1
    for t in headers + footers:
        if m := THESIS.search(t.replace(" ", "")):
            meta["thesis"] = m.group(0)
            if s := re.search(r"([\u4e00-\u9fff]{2,12}大学)", t):
                meta["school"] = s.group(1)
            return meta
    for name, n in names.most_common():
        if "傅增湘" in name or len(name) > 16 or re.search(r"[《》]|参考文献|第.章|摘要|目录", name):
            continue
        if JOURNAL_WORD.search(name):
            meta["journal"] = name
            break
    return meta


THESIS = re.compile(r"(?:硕士|博士)(?:学位)?论文")
JOURNAL_WORD = re.compile(
    r"(?:学报|杂志|论坛|天地|月刊|季刊|丛刊|图书馆|文献|博物|档案|出版|收藏|书法|文史|史学|实践|学刊|通讯|"
    r"世界|周刊|晚报|日报|学林|书品|文物|拍卖|艺术|书画|典籍|研究$|与文化|工作|学报|集刊|辑刊|年鉴|论丛|译丛|书目|藏书|读书|学苑|古籍)")


def _page_range(page_labels: dict[int, str], n_pages: int) -> tuple[str, str] | None:
    offsets = Counter(int(v) - k for k, v in page_labels.items() if v.isdigit())
    if not offsets:
        return None
    off, cnt = offsets.most_common(1)[0]
    if cnt < 2 and len(page_labels) > 1:
        return None
    start, end = 1 + off, n_pages + off
    if start < 1 or end > 3000:
        return None
    return str(start), str(end)


def _title_from_hint(hint: str) -> tuple[str, str]:
    hint = re.sub(r"_+(?=——)", "", hint)
    hint = re.sub(r"_+", " ", hint).strip()
    hint = re.sub(r"\s+(?=[》”）])|(?<=[《“（])\s+", "", hint)
    hint = re.sub(r"(?<=[\u4e00-\u9fff》”])\s+(?=[\u4e00-\u9fff《“])", "", hint)
    if "——" in hint and not hint.startswith("——"):
        main, sub = hint.split("——", 1)
        return main.strip(), sub.strip()
    return hint, ""


def build(src: dict, out_dir: Path, mode: str) -> dict:
    sc = json.loads((out_dir / "structured_content.json").read_text(encoding="utf-8"))
    sid = src["id"]
    doc = {
        "id": sid, "title": src["title_hint"], "subtitle": "", "authors": [], "abstract": "",
        "keywords": [], "source_note": "", "meta": {}, "blocks": [],
    }
    headers, footers, page_labels = [], [], {}
    raw = []
    pua = 0
    for page in sc["pages"]:
        pno = page["page_idx"] + 1
        for b in page["blocks"]:
            typ = b.get("type")
            content = b.get("content") or ""
            if typ in DISCARD:
                text = clean_text(content) if isinstance(content, str) else ""
                if typ == "header":
                    headers.append(text)
                elif typ == "footer":
                    footers.append(text)
                elif typ == "page_number" and re.fullmatch(r"\d{1,4}", text):
                    page_labels[pno] = text
                continue
            if typ == "image":
                x0, y0, x1, y1 = b.get("bbox", [0, 0, 1, 1])
                if (x1 - x0) * (y1 - y0) < 0.015:
                    continue
                img = b.get("image_source") or ""
                asset = ""
                if img and (out_dir / img).exists():
                    dest = ASSETS / sid / Path(img).name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if not dest.exists():
                        shutil.copy2(out_dir / img, dest)
                    asset = f"../assets/{sid}/{dest.name}"
                cap = clean_text(" ".join(_as_text(c) for c in b.get("captions") or []))
                raw.append({"kind": "image", "text": cap, "page": pno, "asset": asset})
                for fn in b.get("footnotes") or []:
                    raw.append({"kind": "caption", "text": clean_text(fn), "page": pno})
                continue
            if typ == "table":
                cap = clean_text(" ".join(_as_text(c) for c in b.get("captions") or []))
                raw.append({"kind": "table", "text": content if isinstance(content, str) else json.dumps(content, ensure_ascii=False),
                            "page": pno, "caption": cap})
                continue
            if isinstance(content, list):
                content = "\n".join(_as_text(c) for c in content)
            text = clean_text(content)
            if not text:
                continue
            pua += len(PUA.findall(text))
            text = PUA.sub("〓", text)
            kind = {"doc_title": "title", "paragraph_title": "heading", "ref_text": "reference",
                    "page_footnote": "footnote"}.get(typ, "text")
            raw.append({"kind": kind, "text": text, "page": pno, "level": b.get("level") or 0,
                        "cont": bool(b.get("continues_prev"))})

    # ---- front matter -------------------------------------------------
    # The curated file name is the most reliable title (CNKI text layers
    # sometimes carry wrong glyph mappings); the PDF title block is only
    # located so it can be removed from the body.
    doc["title"], doc["subtitle"] = _title_from_hint(src["title_hint"])
    title_idx = None
    for i, b in enumerate(raw[:15]):
        if b["kind"] not in ("title", "heading", "text"):
            continue
        score = _similar(b["text"], src["title_hint"])
        if score > 0.6 or (b["kind"] == "title" and score > 0.35):
            title_idx = i
            break
    if len(re.sub(r"\W", "", doc["title"])) <= 4:
        cand = title_idx if title_idx is not None else next((i for i, b in enumerate(raw[:6]) if b["kind"] == "title"), None)
        if cand is not None and len(raw[cand]["text"]) <= 100:
            doc["title"] = raw[cand]["text"]
            title_idx = cand
    if title_idx is not None:
        raw[title_idx]["kind"] = "drop"
        nxt = title_idx + 1
        if nxt < len(raw) and raw[nxt]["kind"] in ("text", "heading", "title") and raw[nxt]["text"].startswith(("——", "—", "－")):
            doc["subtitle"] = doc["subtitle"] or raw[nxt]["text"].lstrip("—－ ")
            raw[nxt]["kind"] = "drop"

    zone_end = (title_idx or 0) + 12
    en_mode = False
    for i, b in enumerate(raw):
        if b["kind"] not in ("text", "footnote", "heading"):
            continue
        t = b["text"]
        if META_FOOT.match(t) and len(t) < 400:
            doc["meta"].setdefault("notes", []).append(t)
            b["kind"] = "drop"
            continue
        if i > zone_end + 25:
            continue
        if (m := ABSTRACT.match(t)) and len(t) > 8:
            doc["abstract"] = doc["abstract"] or m.group(1).strip()
            b["kind"] = "drop"
            continue
        if m := KEYWORDS.match(t):
            doc["keywords"] = doc["keywords"] or split_keywords(m.group(1))
            b["kind"] = "drop"
            continue
        if CLASS_LINE.search(t) and len(t) < 250:
            doc["meta"]["classification"] = (doc["meta"].get("classification", "") + " " + t).strip()
            b["kind"] = "drop"
            continue
        if EN_LINE.match(t):
            doc["meta"].setdefault("english", []).append(t)
            b["kind"] = "drop"
            en_mode = True
            continue
        if i > zone_end:
            continue
        if title_idx is not None and title_idx < i <= title_idx + 4 and b["kind"] == "text":
            line = BYLINE_NOISE.sub(" ", re.sub(r"<sup>.*?</sup>", "", t)).strip()
            if (m := NAME_AFFIL.match(line)) and not doc["authors"]:
                doc["authors"] = [m.group(1)]
                doc["meta"].setdefault("affiliation", m.group(2))
                b["kind"] = "byline"
                continue
            names = _relaxed_names(line)
            if names and not doc["authors"]:
                doc["authors"] = names
                b["kind"] = "byline"
                continue
            if AFFIL_WORD.search(line) and len(line) < 80 and not _ends_terminal_text(line):
                doc["meta"].setdefault("affiliation", line.strip("（）()"))
                b["kind"] = "byline"
                continue
        if m := AUTHOR_AFFIL.match(t):
            if not doc["authors"]:
                doc["authors"] = split_authors(m.group(1))
                doc["meta"]["affiliation"] = m.group(2)
                b["kind"] = "drop"
                continue
        if (m := AUTHOR_LINE.match(t)) and len(m.group(1)) <= 40:
            doc["authors"] = doc["authors"] or split_authors(m.group(1))
            b["kind"] = "drop"
            continue
        bare = re.sub(r"[\d\*①②③,，●■◆]+", " ", t).strip()
        if not doc["authors"] and len(t) <= 30 and NAME_ONLY.match(bare) and split_authors(bare):
            doc["authors"] = split_authors(bare)
            b["kind"] = "drop"
            continue
        if AFFILIATION.match(t) and len(t) < 150:
            doc["meta"].setdefault("affiliation", t.strip("（）()"))
            b["kind"] = "drop"
            continue
        if en_mode and re.fullmatch(r"[\x00-\x7f\u2018-\u201d\u00b7]+", t):
            doc["meta"].setdefault("english", []).append(t)
            b["kind"] = "drop"
            continue

    # ---- body blocks ---------------------------------------------------
    blocks: list[dict] = []
    mode_ref = False
    for b in raw:
        kind, t, page = b["kind"], b.get("text", ""), b["page"]
        if kind == "drop":
            continue
        if kind == "byline":
            blocks.append({"type": "byline", "text": t, "page": page})
            continue
        if kind == "image":
            blocks.append({"type": "image", "text": t, "page": page, "asset": b["asset"]})
            continue
        if kind == "table":
            blocks.append({"type": "table", "text": t, "page": page, "caption": b.get("caption", "")})
            continue
        if kind == "caption":
            blocks.append({"type": "caption", "text": t, "page": page})
            continue
        if kind == "footnote":
            if blocks and blocks[-1]["type"] == "footnote" and not (t[:1] in CIRCLED or re.match(r"^[\[［]?\d", t)):
                blocks[-1]["text"] += t
            else:
                blocks.append({"type": "footnote", "text": t, "page": page})
            continue
        if kind in ("heading", "title") or (kind == "text" and len(t) <= 30 and HEADING.match(t) and not t.endswith("。")):
            if REF_HEAD.match(t.strip("［］[]【】")) or re.fullmatch(r"[［\[【]?\s*(?:参考文献|注释|注\s*释)\s*[］\]】]?[：:]?", t):
                mode_ref = True
                blocks.append({"type": "heading", "level": 3, "text": t.strip("［］[]【】：:"), "page": page})
                continue
            if kind == "heading" and len(t) > 60:
                blocks.append({"type": "paragraph", "text": t, "page": page})
                continue
            mode_ref = False if HEADING.match(t) else mode_ref
            level = 2 if (b.get("level") or 2) <= 2 else 3
            blocks.append({"type": "heading", "level": level, "text": t, "page": page})
            continue
        if kind == "reference" or (mode_ref and (t[:1] in CIRCLED or re.match(r"^[\[［]\d{1,3}[\]］]", t))):
            if blocks and blocks[-1]["type"] == "reference" and not (t[:1] in CIRCLED or re.match(r"^[\[［]?\d{1,3}[\]］\.、]", t)):
                blocks[-1]["text"] += t
            else:
                blocks.append({"type": "reference", "text": t, "page": page})
            continue
        if (m := SOURCE_NOTE.match(t)) and len(t) < 200:
            doc["source_note"] = doc["source_note"] or m.group(1)
            blocks.append({"type": "source_note", "text": t, "page": page})
            continue
        prev = next((x for x in reversed(blocks) if x["type"] in ("paragraph", "heading")), None)
        cross_page = prev is not None and page != prev.get("page_end", prev["page"])
        if prev is not None and prev["type"] == "paragraph" and not ITEM_START.match(t) \
                and (b.get("cont") or (cross_page and _ends_open(prev["text"]))):
            prev["text"] += t
            if page != prev["page"]:
                prev["page_end"] = page
            continue
        blocks.append({"type": "paragraph", "text": t, "page": page})

    meta = _journal_meta(headers, footers, doc["meta"].get("classification", ""))
    for k, v in meta.items():
        doc["meta"].setdefault(k, v)
    if not doc["meta"].get("year"):
        for note in doc["meta"].get("notes", []):
            if m := re.search(r"收稿日期\D{0,4}((?:19|20)\d{2})", note):
                doc["meta"]["year_received"] = m.group(1)
                break
    if page_labels:
        doc["meta"]["page_labels"] = {str(k): v for k, v in sorted(page_labels.items())}
        rng = None if doc["meta"].get("thesis") else _page_range(page_labels, int(src["pages"] or 0))
        if rng:
            doc["meta"]["page_start"], doc["meta"]["page_end"] = rng
        elif doc["meta"].get("page_start") and doc["meta"].get("page_count"):
            doc["meta"]["page_end"] = str(int(doc["meta"]["page_start"]) + int(doc["meta"]["page_count"]) - 1)
    doc["blocks"] = number_blocks(blocks)
    doc["quality"] = {
        "extractor": f"mineru-{mode}",
        "text_layer": "ocr" if mode == "ocr" else "pdf",
        "pua_replaced": pua,
    }
    return doc
