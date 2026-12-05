"""Group the same article held in several databases (知网 / 万方 / 维普 / 网络转载).

Similarity = containment of sampled character 5-gram shingles after
traditional->simplified folding, so an excerpt inside a full paper is caught
as well. Each group gets one canonical member (best text quality); the others
stay readable but are excluded from retrieval chunks so one paper does not
count as several independent pieces of evidence.

Writes data/manifest/dedup.json and updates canonical/alternates in extracted JSON.
"""
from __future__ import annotations

import csv
import json
import re
import zlib

import opencc

from kb.config import EXTRACTED, MANIFEST
from kb.doc import body_chars

CC = opencc.OpenCC("t2s")
ORIGIN_RANK = {"cnki": 0, "wanfang": 1, "vip": 2, "web": 3, "book": 4, "img": 5}


def shingles(text: str, k: int = 5, keep_mod: int = 4) -> set[int]:
    s = re.sub(r"[^\u4e00-\u9fff]", "", CC.convert(text))
    out = set()
    for i in range(len(s) - k + 1):
        h = zlib.crc32(s[i:i + k].encode())
        if h % keep_mod == 0:
            out.add(h)
    return out


def quality_key(doc: dict, src: dict):
    q = doc.get("quality", {})
    layer = q.get("text_layer", "")
    # native text layer > fresh VLM OCR > RTF transcription > old OCR layer
    layer_rank = {"pdf": 0, "ocr": 1, "rtf": 2, "pdf-ocr-layer": 3}.get(layer, 4)
    return (layer_rank, q.get("pua_replaced", 0) > 20, ORIGIN_RANK.get(src["origin"], 9), -body_chars(doc))


def main():
    srcs = {r["id"]: r for r in csv.DictReader(open(MANIFEST, encoding="utf-8-sig"))}
    docs, sh = {}, {}
    for p in sorted(EXTRACTED.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        docs[d["id"]] = d
        text = "".join(b["text"] for b in d["blocks"] if b["type"] in ("paragraph", "heading", "verse"))
        sh[d["id"]] = shingles(text)

    ids = [i for i in docs if len(sh[i]) >= 20]
    parent = {i: i for i in docs}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    pairs = []
    for a_i, a in enumerate(ids):
        sa = sh[a]
        for b in ids[a_i + 1:]:
            sb = sh[b]
            small, big = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
            if len(small) < 0.15 * len(big):
                continue
            inter = len(small & big)
            cont = inter / len(small)
            if cont >= 0.6:
                ratio = len(small) / len(big)
                rel = "duplicate" if ratio >= 0.6 else "excerpt"
                pairs.append({"a": a, "b": b, "containment": round(cont, 3), "size_ratio": round(ratio, 3), "relation": rel})
                if rel == "duplicate":
                    parent[find(a)] = find(b)

    groups = {}
    for i in docs:
        groups.setdefault(find(i), []).append(i)
    result = {"groups": [], "excerpts": [p for p in pairs if p["relation"] == "excerpt"], "pairs": pairs}
    gnum = 0
    for members in groups.values():
        if len(members) == 1:
            d = docs[members[0]]
            d.update(canonical=True, alternates=[], dedup_group="")
            continue
        gnum += 1
        members.sort(key=lambda i: quality_key(docs[i], srcs[i]))
        gid = f"g{gnum:03d}"
        canon = members[0]
        result["groups"].append({"group": gid, "canonical": canon, "members": members,
                                 "titles": [docs[m]["title"] for m in members]})
        for m in members:
            docs[m].update(canonical=(m == canon), dedup_group=gid,
                           alternates=[x for x in members if x != m])
    for d in docs.values():
        (EXTRACTED / f"{d['id']}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    out = MANIFEST.parent / "dedup.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(docs)} docs, {len(result['groups'])} duplicate groups, "
          f"{sum(len(g['members']) - 1 for g in result['groups'])} non-canonical, {len(result['excerpts'])} excerpt pairs")


if __name__ == "__main__":
    main()
