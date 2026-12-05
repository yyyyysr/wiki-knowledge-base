"""Wiki maintenance helpers.

    python s06_wiki.py stubs   # create source summary stubs for canonical docs (never overwrites non-stub pages)
    python s06_wiki.py index   # regenerate wiki/index.md from page frontmatter
    python s06_wiki.py lint    # report dead links, orphans, pages without sources, uncited paragraphs
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from collections import defaultdict

from kb.config import CORPUS, EXPORT, WIKI
from kb.wiki import LINK, load_pages, split_frontmatter

TODAY = dt.date.today().isoformat()
TYPE_DIRS = {
    "person": ("people", "人物"), "book": ("books", "书籍（具体版本）"), "work": ("works", "傅增湘著述与项目"),
    "place": ("places", "地点"), "org": ("orgs", "机构"), "event": ("events", "事件"),
    "concept": ("concepts", "概念"), "story": ("stories", "藏园故事"), "case": ("cases", "史料疑案"),
    "synthesis": ("synthesis", "综述"), "source": ("sources", "文献摘要"), "guide": ("guide", "网站导览与玩法"),
}
# Pages that describe the website itself rather than historical claims; they cite no corpus sources.
SITE_TYPES = ("meta", "source", "guide")


def yaml_list(xs):
    return "[" + ", ".join(json.dumps(x, ensure_ascii=False) for x in xs) + "]"


def make_stubs():
    docs = json.loads((EXPORT / "documents.json").read_text(encoding="utf-8"))
    out_dir = WIKI / "sources"
    out_dir.mkdir(parents=True, exist_ok=True)
    made = kept = removed = 0
    for d in docs:
        if not d["canonical"]:
            stale = out_dir / f"src-{d['doc_id']}.md"
            if stale.exists() and split_frontmatter(stale.read_text(encoding="utf-8"))[0].get("status") == "stub":
                stale.unlink()
                removed += 1
            continue
        path = out_dir / f"src-{d['doc_id']}.md"
        if path.exists():
            fm, _ = split_frontmatter(path.read_text(encoding="utf-8"))
            if fm.get("status") != "stub":
                kept += 1
                continue
        full = json.loads((EXPORT / "docs" / f"{d['doc_id']}.json").read_text(encoding="utf-8"))
        headings = [b["text"] for b in full["blocks"] if b["type"] == "heading" and b.get("level", 2) == 2][:12]
        first = next((b for b in full["blocks"] if b["type"] == "paragraph" and len(b["text"]) > 40), None)
        summary = (d["abstract"] or (first["text"] if first else ""))[:60].replace("\n", " ")
        lines = [
            "---",
            f"id: src-{d['doc_id']}",
            "type: source",
            f"title: {json.dumps(d['title'], ensure_ascii=False)}",
            f"doc: {d['doc_id']}",
            f"authors: {yaml_list(d['authors'])}",
            f"year: {json.dumps(d['year'])}",
            f"origin: {d['origin']}",
            f"citation: {json.dumps(d['citation'], ensure_ascii=False)}",
            f"keywords: {yaml_list(d['keywords'])}",
            f"alternates: {yaml_list(d['alternates'])}",
            f"summary: {json.dumps(summary, ensure_ascii=False)}",
            f"sources: [{d['doc_id']}]",
            "status: stub",
            f"updated: {TODAY}",
            "---",
            "",
            f"# {d['title']}",
            "",
            f"- 全文：[[{d['doc_id']}]]　原件：`{d['raw_path']}`",
            f"- 出处：{d['citation']}",
        ]
        if d["alternates"]:
            lines.append("- 其他数据库副本：" + "、".join(f"[[{a}]]" for a in d["alternates"]))
        lines.append("")
        if d["abstract"]:
            lines += ["## 原文摘要", "", d["abstract"], ""]
        elif first:
            lines += ["## 开篇", "", first["text"][:300] + ("……" if len(first["text"]) > 300 else "") + f"（[[{d['doc_id']}#^{first['bid']}|开篇]]）", ""]
        if headings:
            lines += ["## 结构", ""] + [f"- {h}" for h in headings] + [""]
        lines += ["## 要点", "", "> 待 LLM 摄入：按 `AGENTS.md` 第六节补写内容提要、要点、涉及实体、可用于的栏目。", ""]
        path.write_text("\n".join(lines), encoding="utf-8")
        made += 1
    print(f"source stubs written: {made}; kept (already curated): {kept}; removed (now duplicates): {removed}")


def build_index():
    pages = load_pages()
    groups = defaultdict(list)
    for p in pages:
        if p["type"] in TYPE_DIRS:
            groups[p["type"]].append(p)
    lines = ["---", "id: index", "type: meta", "title: 索引", f"updated: {TODAY}", "---", "", "# 傅增湘知识库索引", "",
             "本页由 `pipeline/s06_wiki.py index` 生成，列出 wiki 中的全部页面。阅读规范见 [[AGENTS]]，目的见 [[purpose]]，综述见 [[overview]]，年谱见 [[timeline]]。", ""]
    order = ["guide", "person", "event", "story", "case", "book", "work", "place", "org", "concept", "synthesis", "source"]
    for t in order:
        items = groups.get(t, [])
        if not items:
            continue
        _, label = TYPE_DIRS[t]
        curated = sum(1 for p in items if p["fm"].get("status") != "stub")
        lines += [f"## {label}（{len(items)}，已编写 {curated}）", ""]
        if t == "event":
            items.sort(key=lambda p: str(p["fm"].get("date", "")))
        elif t == "source":
            items.sort(key=lambda p: (p["fm"].get("status") == "stub", p["id"]))
        else:
            items.sort(key=lambda p: p["title"])
        for p in items:
            status = p["fm"].get("status", "")
            mark = "" if status in ("draft", "reviewed") else "（待摄入）" if t == "source" else "（存根）"
            date = f"{p['fm'].get('date')} " if t == "event" and p["fm"].get("date") else ""
            summary = f" — {p['summary']}" if p["summary"] and t != "source" else ""
            lines.append(f"- {date}[[{p['id']}|{p['title']}]]{mark}{summary}")
        lines.append("")
    (WIKI / "index.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"index.md: {sum(len(v) for v in groups.values())} pages")


def lint():
    pages = load_pages()
    page_ids = {p["id"] for p in pages} | {"AGENTS", "log"}
    corpus_ids = {p.stem for p in CORPUS.glob("*.md")}
    block_ids = {}
    problems = defaultdict(list)
    inbound = defaultdict(int)
    for p in pages:
        for l in p["links"]:
            tgt = l["target"]
            if tgt in page_ids:
                inbound[tgt] += 1
            elif tgt in corpus_ids:
                if l["anchor"].startswith("^"):
                    if tgt not in block_ids:
                        block_ids[tgt] = set(re.findall(r"\^(b\d{4})\s*$", (CORPUS / f"{tgt}.md").read_text(encoding="utf-8"), re.M))
                    if l["anchor"][1:] not in block_ids[tgt]:
                        problems["失效段落锚点"].append(f"{p['id']} → {tgt}#{l['anchor']}")
            else:
                problems["死链"].append(f"{p['id']} → {tgt}")
        if p["type"] not in SITE_TYPES and not p["fm"].get("sources"):
            problems["缺 sources 字段"].append(p["id"])
        if p["type"] in ("person", "book", "event", "story", "case") and p["fm"].get("status") != "stub":
            paras = [x for x in re.split(r"\n\s*\n", p["body"])
                     if len(x) > 80 and not x.lstrip().startswith(("#", "|", ">", "**一句话**"))]
            uncited = [x[:30] for x in paras if not LINK.search(x)]
            if uncited:
                problems["无出处段落"].append(f"{p['id']}: {len(uncited)} 段，如「{uncited[0]}…」")
        for rel in p["fm"].get("relations") or []:
            if isinstance(rel, dict) and not rel.get("evidence"):
                problems["关系缺证据"].append(f"{p['id']} → {rel.get('target')} ({rel.get('type')})")
    for p in pages:
        if p["type"] not in ("meta", "source") and inbound[p["id"]] == 0:
            problems["孤儿页（无入链）"].append(p["id"])
    stubs = [p["id"] for p in pages if p["fm"].get("status") == "stub" and p["type"] != "source"]
    if stubs:
        problems["存根页"].extend(stubs)
    if not problems:
        print("lint: no problems")
    for k, v in problems.items():
        print(f"\n## {k}（{len(v)}）")
        for x in v[:40]:
            print(f"- {x}")
        if len(v) > 40:
            print(f"- … 另有 {len(v) - 40} 条")


SNAPSHOT = EXPORT.parent / "manifest" / "anchor_snapshot.json"


def _block_texts(doc_id: str) -> dict[str, str]:
    p = EXPORT.parent / "extracted" / f"{doc_id}.json"
    if not p.exists():
        return {}
    return {b["bid"]: b["text"] for b in json.loads(p.read_text(encoding="utf-8"))["blocks"]}


def snapshot():
    """Record the text behind every [[doc#^bid]] cited in the wiki (run before changing extraction)."""
    snap = {}
    for p in load_pages():
        for l in p["links"]:
            if l["anchor"].startswith("^"):
                key = f"{l['target']}#{l['anchor'][1:]}"
                if key not in snap:
                    snap[key] = _block_texts(l["target"]).get(l["anchor"][1:], "")
    SNAPSHOT.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"snapshot: {len(snap)} cited blocks")


def remap():
    """After re-extraction, repoint wiki anchors whose block ids moved (exact text match)."""
    snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    moves, lost, fuzzy = {}, [], []
    cache = {}
    for key, text in snap.items():
        doc, bid = key.split("#")
        blocks = cache.setdefault(doc, _block_texts(doc))
        if blocks.get(bid) == text:
            continue
        new = [b for b, t in blocks.items() if t == text] or [b for b, t in blocks.items() if text and text[:60] in t]
        if new:
            moves[key] = new[0]
            continue
        best, score = _fuzzy_block(text, blocks)
        if best and score >= 0.6:
            moves[key] = best
            fuzzy.append(f"{key} → {best} ({score:.2f})")
        else:
            lost.append(key)
    if moves:
        for path in WIKI.rglob("*.md"):
            s = path.read_text(encoding="utf-8")
            s2 = s
            for key, nb in moves.items():
                doc, ob = key.split("#")
                s2 = re.sub(rf"\[\[{re.escape(doc)}#\^{ob}(?=[\]|\\])", f"[[{doc}#^{nb}", s2)
            if s2 != s:
                path.write_text(s2, encoding="utf-8")
    snapshot()  # re-baseline so a second run cannot shift anchors again
    print(f"anchors moved: {len(moves)} (fuzzy {len(fuzzy)}); unresolved: {len(lost)}")
    for k in fuzzy:
        print("  fuzzy:", k)
    for k in lost:
        print("  unresolved:", k)


def _norm_cmp(s: str) -> str:
    import opencc
    global _CC
    if "_CC" not in globals():
        _CC = opencc.OpenCC("t2s")
    return re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", _CC.convert(re.sub(r"<[^>]+>", "", s)))


def _fuzzy_block(text: str, blocks: dict[str, str]) -> tuple[str | None, float]:
    """Best block for re-OCR'd text: max of overall similarity and coverage of the old text."""
    from difflib import SequenceMatcher
    old = _norm_cmp(text)
    if len(old) < 8:
        return None, 0.0
    best, best_score = None, 0.0
    for bid, t in blocks.items():
        cand = _norm_cmp(t)
        if not cand or not (0.3 * len(old) <= len(cand) <= 4 * len(old)):
            continue
        sm = SequenceMatcher(None, old, cand, autojunk=False)
        if sm.real_quick_ratio() < 0.3:
            continue
        cover = sum(m.size for m in sm.get_matching_blocks()) / len(old)
        score = max(sm.ratio(), 0.9 * cover)
        if score > best_score:
            best, best_score = bid, score
    return best, best_score


def precision(fix: bool = False):
    """Check that each [[doc#^bid]] points at the paragraph that actually carries the claim.

    Compares the wiki sentence before the link with the cited block and with the
    other blocks of the same retrieval chunk (citations were often taken from the
    first block of a chunk). Reports clearly better matches; ``--fix`` rewrites them.
    """
    import sqlite3
    from kb.config import INDEX
    con = sqlite3.connect(INDEX / "kb.sqlite")
    chunk_of = {}
    for doc, bids in con.execute("SELECT doc_id, block_ids FROM chunks"):
        lst = json.loads(bids)
        for b in lst:
            chunk_of[(doc, b)] = lst
    texts = {}

    def block_text(doc, bid):
        if doc not in texts:
            texts[doc] = _block_texts(doc)
        return texts[doc].get(bid, "")

    def grams(s):
        s = re.sub(r"[^\u4e00-\u9fff0-9]", "", s)
        return {s[i:i + 2] for i in range(len(s) - 1)}

    changes = []
    for path in sorted(WIKI.rglob("*.md")):
        if path.parent.name == "sources" or path.name in ("AGENTS.md", "log.md"):
            continue
        text = path.read_text(encoding="utf-8")
        for m in LINK.finditer(text):
            doc, anchor = m.group(1).strip(), (m.group(2) or "")
            if not anchor.startswith("^"):
                continue
            bid = anchor[1:]
            line_start = text.rfind("\n", 0, m.start()) + 1
            ctx = re.sub(r"\[\[[^\]]+\]\]", "", text[max(line_start, m.start() - 90):m.start()])
            g = grams(ctx)
            if len(g) < 6:
                continue
            cur = len(g & grams(block_text(doc, bid))) / len(g)
            best, best_s = bid, cur
            for other in chunk_of.get((doc, bid), []):
                s = len(g & grams(block_text(doc, other))) / len(g)
                if s > best_s:
                    best, best_s = other, s
            if best != bid and best_s >= 0.3 and best_s > cur * 1.6:
                changes.append((path, m.start(), m.end(), m.group(0), m.group(0).replace(f"#^{bid}", f"#^{best}"), cur, best_s))
    for path, _s, _e, old, new, a, b in changes:
        print(f"{path.relative_to(WIKI)}: {old} → #{new.split('#')[1][:6]} ({a:.2f} → {b:.2f})")
    if fix:
        for path in {c[0] for c in changes}:
            s = path.read_text(encoding="utf-8")
            for _p, start, end, old, new, *_ in sorted((c for c in changes if c[0] == path), key=lambda c: -c[1]):
                if s[start:end] == old:
                    s = s[:start] + new + s[end:]
            path.write_text(s, encoding="utf-8")
    print(f"precision: {len(changes)} citations {'fixed' if fix else 'could point more precisely'}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "index"
    if cmd == "precision":
        precision(fix="--fix" in sys.argv)
    else:
        {"stubs": make_stubs, "index": build_index, "lint": lint, "snapshot": snapshot, "remap": remap}[cmd]()
