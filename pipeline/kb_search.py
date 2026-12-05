"""Search the knowledge base (corpus chunks + wiki pages).

    python kb_search.py 扬子法言 赵万里          # all terms must match (AND)
    python kb_search.py "乐府诗集" --wiki         # search wiki pages instead
    python kb_search.py 通典 --doc cnki-0123      # restrict to one document
    python kb_search.py 水灾 --all                # include non-canonical duplicates' docs (chunks only exist for canonical)

Terms are folded traditional->simplified. Terms of 3+ characters use the FTS5
trigram index; shorter terms fall back to substring matching.
Library use: ``from kb_search import search`` -> list of dicts.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys

import opencc

from kb.config import INDEX

CC = opencc.OpenCC("t2s")


def _fts_phrase(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def search(terms: list[str], *, wiki: bool = False, doc: str | None = None, limit: int = 20,
           db: str | None = None) -> list[dict]:
    con = sqlite3.connect(f"file:{db or INDEX / 'kb.sqlite'}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    folded = [CC.convert(t) for t in terms if t.strip()]
    long_terms = [t for t in folded if len(t) >= 3]
    short_terms = [t for t in folded if len(t) < 3]
    table, fts = ("wiki_pages", "wiki_fts") if wiki else ("chunks", "chunks_fts")
    where, params = [], []
    if long_terms:
        where.append(f"t.rowid IN (SELECT rowid FROM {fts} WHERE {fts} MATCH ?)")
        params.append(" AND ".join(_fts_phrase(t) for t in long_terms))
    for t in short_terms:
        where.append("t.fold LIKE ?")
        params.append(f"%{t}%")
    if doc and not wiki:
        where.append("t.doc_id = ?")
        params.append(doc)
    if wiki:
        sql = f"SELECT t.page_id, t.path, t.type, t.title, t.summary, t.fold FROM {table} t"
    else:
        sql = ("SELECT t.chunk_id, t.doc_id, t.kind, t.heading, t.block_ids, t.page_start, t.page_end, t.text, t.fold, "
               "d.title, d.authors, d.citation, d.year FROM chunks t JOIN documents d ON d.doc_id = t.doc_id")
    if where:
        sql += " WHERE " + " AND ".join(where)
    rows = [dict(r) for r in con.execute(sql, params)]
    weight = {"notes": 0.25, "abstract": 1.5}
    for r in rows:
        f = r.pop("fold")
        hits = [f.count(t) for t in folded]
        r["score"] = round(sum(min(h, 5) for h in hits) * weight.get(r.get("kind"), 1.0), 2)
    rows.sort(key=lambda r: -r["score"])
    con.close()
    return rows[:limit]


_MODEL = None
BGE_QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："


def semantic(query: str, k: int = 20) -> list[dict]:
    """Dense retrieval over data/index/embeddings.npy (needs sentence-transformers)."""
    global _MODEL
    import numpy as np
    meta = json.loads((INDEX / "embeddings_ids.json").read_text(encoding="utf-8"))
    vecs = np.load(INDEX / "embeddings.npy").astype("float32")
    if _MODEL is None:
        from modelscope import snapshot_download
        from sentence_transformers import SentenceTransformer
        _MODEL = SentenceTransformer(snapshot_download(meta["model"]))
    q = _MODEL.encode([BGE_QUERY_PREFIX + query], normalize_embeddings=True)[0]
    scores = vecs @ q
    top = scores.argsort()[::-1][:k]
    return [{**meta["rows"][i], "sim": float(scores[i])} for i in top]


def hybrid(query: str, k: int = 10) -> list[dict]:
    """Reciprocal-rank fusion of keyword (FTS) and dense results over corpus chunks."""
    terms = query.split()
    kw = search(terms, limit=50)
    dense = [r for r in semantic(query, 50) if r["kind"] == "chunk"]
    fused: dict[str, float] = {}
    for rank, r in enumerate(kw):
        fused[r["chunk_id"]] = fused.get(r["chunk_id"], 0) + 1 / (60 + rank)
    for rank, r in enumerate(dense):
        fused[r["id"]] = fused.get(r["id"], 0) + 1 / (60 + rank)
    best = sorted(fused, key=fused.get, reverse=True)[:k]
    con = sqlite3.connect(f"file:{INDEX / 'kb.sqlite'}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    out = []
    for cid in best:
        r = con.execute("SELECT c.chunk_id, c.doc_id, c.kind, c.heading, c.block_ids, c.page_start, c.page_end, c.text, "
                        "d.title, d.authors, d.citation, d.year FROM chunks c JOIN documents d ON d.doc_id=c.doc_id "
                        "WHERE c.chunk_id=?", (cid,)).fetchone()
        if r:
            out.append({**dict(r), "score": round(fused[cid], 4)})
    con.close()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("terms", nargs="+")
    ap.add_argument("--semantic", action="store_true", help="hybrid keyword + embedding search (venv only)")
    ap.add_argument("--wiki", action="store_true")
    ap.add_argument("--doc")
    ap.add_argument("-n", "--limit", type=int, default=10)
    ap.add_argument("--full", action="store_true", help="print whole chunk text")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.semantic:
        hits = hybrid(" ".join(args.terms), args.limit)
    else:
        hits = search(args.terms, wiki=args.wiki, doc=args.doc, limit=args.limit)
    if args.json:
        json.dump(hits, sys.stdout, ensure_ascii=False, indent=1)
        return
    for h in hits:
        if args.wiki:
            print(f"[{h['type']}] {h['page_id']} — {h['title']}：{h['summary']}")
            continue
        bids = json.loads(h["block_ids"])
        anchor = f"{h['doc_id']}#^{bids[0]}" if bids else h["doc_id"]
        pages = f" p.{h['page_start']}" + (f"-{h['page_end']}" if h["page_end"] and h["page_end"] != h["page_start"] else "") if h["page_start"] else ""
        print(f"\n== [[{anchor}]]{pages}  {h['title']}（{'、'.join(json.loads(h['authors']))} {h['year']}） score={h['score']}")
        if h["heading"]:
            print(f"   § {h['heading']}")
        text = h["text"] if args.full else h["text"][:400] + ("…" if len(h["text"]) > 400 else "")
        print("   " + text.replace("\n", "\n   "))
        if len(bids) > 1:
            print(f"   blocks: {', '.join(bids)}")


if __name__ == "__main__":
    main()
