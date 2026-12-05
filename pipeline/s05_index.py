"""Build retrieval artefacts from extracted documents (and the wiki, if present).

Outputs
- data/index/kb.sqlite      documents / blocks / chunks / wiki pages + FTS5 (trigram)
- data/index/chunks.jsonl   one retrieval chunk per line (for embedding / external RAG)
- data/export/documents.json   catalogue for the web app
- data/export/docs/<id>.json   render-ready document (metadata + blocks)

Search text is folded traditional->simplified so 藏園 and 藏园 match each other.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3

import opencc

from kb.chunk import chunk_document, plain
from kb.config import CORPUS, EXPORT, EXTRACTED, INDEX, MANIFEST
from kb.doc import body_chars
from kb.render import citation
from kb import wiki as wikilib
from s04_corpus import OVERRIDES, apply_overrides

CC = opencc.OpenCC("t2s")

SCHEMA = """
PRAGMA journal_mode = OFF;
CREATE TABLE documents (
  doc_id TEXT PRIMARY KEY, title TEXT, subtitle TEXT, authors TEXT, origin TEXT, kind TEXT,
  raw_path TEXT, corpus_path TEXT, journal TEXT, year TEXT, issue TEXT, page_range TEXT,
  citation TEXT, abstract TEXT, keywords TEXT, char_count INTEGER, canonical INTEGER,
  dedup_group TEXT, alternates TEXT, quality TEXT, meta TEXT
);
CREATE TABLE blocks (
  doc_id TEXT, bid TEXT, seq INTEGER, type TEXT, text TEXT, page INTEGER, page_end INTEGER,
  PRIMARY KEY (doc_id, bid)
);
CREATE TABLE chunks (
  rowid INTEGER PRIMARY KEY, chunk_id TEXT UNIQUE, doc_id TEXT, seq INTEGER, kind TEXT,
  heading TEXT, block_ids TEXT, page_start INTEGER, page_end INTEGER, text TEXT, chars INTEGER,
  fold TEXT
);
CREATE TABLE wiki_pages (
  rowid INTEGER PRIMARY KEY, page_id TEXT UNIQUE, path TEXT, type TEXT, title TEXT, aliases TEXT,
  summary TEXT, frontmatter TEXT, body TEXT, fold TEXT
);
CREATE TABLE wiki_links (src TEXT, dst TEXT, anchor TEXT, label TEXT);
CREATE TABLE mentions (entity_id TEXT, doc_id TEXT, chunk_id TEXT, alias TEXT, count INTEGER);
CREATE VIRTUAL TABLE chunks_fts USING fts5(fold, heading, content='chunks', content_rowid='rowid', tokenize='trigram');
CREATE VIRTUAL TABLE wiki_fts USING fts5(fold, title, content='wiki_pages', content_rowid='rowid', tokenize='trigram');
CREATE INDEX idx_chunks_doc ON chunks(doc_id);
CREATE INDEX idx_mentions_entity ON mentions(entity_id);
CREATE INDEX idx_links_dst ON wiki_links(dst);
"""


def fold(text: str) -> str:
    return CC.convert(text)


def main():
    rows = {r["id"]: r for r in csv.DictReader(open(MANIFEST, encoding="utf-8-sig"))}
    overrides = json.loads(OVERRIDES.read_text(encoding="utf-8")) if OVERRIDES.exists() else {}
    INDEX.mkdir(parents=True, exist_ok=True)
    (EXPORT / "docs").mkdir(parents=True, exist_ok=True)
    db_path = INDEX / "kb.sqlite"
    tmp = db_path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)

    catalogue, all_chunks = [], []
    for p in sorted(EXTRACTED.glob("*.json")):
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc = apply_overrides(doc, overrides.get(doc["id"], {}))
        src = rows[doc["id"]]
        m = doc.get("meta", {})
        cite = citation(doc, src)
        page_range = "-".join(x for x in (m.get("page_start", ""), m.get("page_end", "")) if x)
        entry = {
            "doc_id": doc["id"], "title": doc["title"], "subtitle": doc.get("subtitle", ""),
            "authors": doc.get("authors", []), "origin": src["origin_name"], "kind": src["kind"],
            "raw_path": f"原始数据/{src['raw_path']}", "corpus_path": f"corpus/{doc['id']}.md",
            "journal": m.get("journal", ""), "year": m.get("year", ""), "issue": m.get("issue", ""),
            "page_range": page_range, "citation": cite, "abstract": doc.get("abstract", ""),
            "keywords": doc.get("keywords", []), "char_count": body_chars(doc),
            "canonical": doc.get("canonical", True), "dedup_group": doc.get("dedup_group", ""),
            "alternates": doc.get("alternates", []), "quality": doc.get("quality", {}),
            "pages": int(src["pages"] or 0),
        }
        catalogue.append(entry)
        con.execute(
            "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (entry["doc_id"], entry["title"], entry["subtitle"], json.dumps(entry["authors"], ensure_ascii=False),
             entry["origin"], entry["kind"], entry["raw_path"], entry["corpus_path"], entry["journal"],
             entry["year"], entry["issue"], page_range, cite, entry["abstract"],
             json.dumps(entry["keywords"], ensure_ascii=False), entry["char_count"], int(entry["canonical"]),
             entry["dedup_group"], json.dumps(entry["alternates"]), json.dumps(entry["quality"], ensure_ascii=False),
             json.dumps(m, ensure_ascii=False)))
        con.executemany(
            "INSERT INTO blocks VALUES (?,?,?,?,?,?,?)",
            [(doc["id"], b["bid"], i, b["type"], b["text"], b.get("page"), b.get("page_end"))
             for i, b in enumerate(doc["blocks"], 1)])
        (EXPORT / "docs" / f"{doc['id']}.json").write_text(
            json.dumps({**entry, "meta": m, "blocks": doc["blocks"]}, ensure_ascii=False), encoding="utf-8")

        if not entry["canonical"]:
            continue
        for c in chunk_document(doc):
            c.update(doc_id=doc["id"], title=doc["title"], authors=entry["authors"], citation=cite,
                     year=entry["year"], origin=entry["origin"])
            c["embed_text"] = f"{doc['title']}" + (f" > {c['heading']}" if c["heading"] else "") + f"\n{c['text']}"
            all_chunks.append(c)

    con.executemany(
        "INSERT INTO chunks (chunk_id, doc_id, seq, kind, heading, block_ids, page_start, page_end, text, chars, fold)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(c["chunk_id"], c["doc_id"], c["seq"], c["kind"], c["heading"], json.dumps(c["block_ids"]),
          c["page_start"], c["page_end"], c["text"], len(c["text"]), fold(c["title"] + "\n" + c["text"]))
         for c in all_chunks])
    con.execute("INSERT INTO chunks_fts(rowid, fold, heading) SELECT rowid, fold, heading FROM chunks")

    pages = wikilib.load_pages()
    for pg in pages:
        con.execute(
            "INSERT INTO wiki_pages (page_id, path, type, title, aliases, summary, frontmatter, body, fold) VALUES (?,?,?,?,?,?,?,?,?)",
            (pg["id"], pg["path"], pg["type"], pg["title"], json.dumps(pg["aliases"], ensure_ascii=False),
             pg["summary"], json.dumps(pg["fm"], ensure_ascii=False), pg["body"], fold(pg["title"] + "\n" + pg["body"])))
        con.executemany("INSERT INTO wiki_links VALUES (?,?,?,?)",
                        [(pg["id"], l["target"], l["anchor"], l["label"]) for l in pg["links"]])
    con.execute("INSERT INTO wiki_fts(rowid, fold, title) SELECT rowid, fold, title FROM wiki_pages")

    mentions = wikilib.count_mentions(pages, all_chunks, fold)
    con.executemany("INSERT INTO mentions VALUES (?,?,?,?,?)", mentions)
    con.commit()
    con.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('integrity-check')")
    con.close()
    db_path.unlink(missing_ok=True)
    tmp.rename(db_path)

    with open(INDEX / "chunks.jsonl", "w", encoding="utf-8") as fh:
        for c in all_chunks:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    (EXPORT / "documents.json").write_text(json.dumps(catalogue, ensure_ascii=False, indent=1), encoding="utf-8")
    wikilib.export(pages, mentions, EXPORT)
    sizes = [len(c["text"]) for c in all_chunks if c["kind"] == "body"]
    sizes.sort()
    med = sizes[len(sizes) // 2] if sizes else 0
    print(f"documents={len(catalogue)} canonical={sum(e['canonical'] for e in catalogue)} "
          f"chunks={len(all_chunks)} (body median {med} chars) wiki_pages={len(pages)} mentions={len(mentions)}")


if __name__ == "__main__":
    main()
