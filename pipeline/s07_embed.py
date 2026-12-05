"""Optional: dense embeddings for hybrid retrieval.

Embeds data/index/chunks.jsonl (corpus chunks) and wiki pages with a local
Chinese embedding model and writes
    data/index/embeddings.npy        float16 [n, dim], L2-normalised
    data/index/embeddings_ids.json   row -> {"kind": "chunk"|"wiki", "id": ...}

Run with the project venv (needs sentence-transformers):
    ..\\.venv\\Scripts\\python s07_embed.py [--model BAAI/bge-small-zh-v1.5]
The model is fetched from ModelScope on first use.
"""
from __future__ import annotations

import argparse
import json

import numpy as np

from kb.config import INDEX
from kb.wiki import load_pages


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="BAAI/bge-small-zh-v1.5")
    ap.add_argument("--batch", type=int, default=64)
    args = ap.parse_args()
    from modelscope import snapshot_download
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(snapshot_download(args.model))
    ids, texts = [], []
    with open(INDEX / "chunks.jsonl", encoding="utf-8") as fh:
        for line in fh:
            c = json.loads(line)
            ids.append({"kind": "chunk", "id": c["chunk_id"]})
            texts.append(c["embed_text"][:1000])
    for p in load_pages():
        if p["type"] in ("meta",):
            continue
        ids.append({"kind": "wiki", "id": p["id"]})
        texts.append(f"{p['title']}\n{p['summary']}\n{p['body']}"[:1000])
    vecs = model.encode(texts, batch_size=args.batch, normalize_embeddings=True, show_progress_bar=True)
    np.save(INDEX / "embeddings.npy", vecs.astype(np.float16))
    (INDEX / "embeddings_ids.json").write_text(json.dumps({"model": args.model, "rows": ids}, ensure_ascii=False), encoding="utf-8")
    print(f"embedded {len(ids)} items, dim={vecs.shape[1]}")


if __name__ == "__main__":
    main()
