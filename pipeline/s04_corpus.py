"""Render clean full-text Markdown (corpus/<id>.md) and the image catalogue.

Manual corrections live in data/manifest/overrides.json:
    {"cnki-0012": {"title": "...", "authors": ["..."], "meta": {"year": "2013"}}}
They are applied on top of the extracted JSON every run, so re-extraction never
loses human fixes.
"""
from __future__ import annotations

import csv
import json
import re
import shutil

from PIL import Image

from kb.config import ASSETS, CORPUS, EXPORT, EXTRACTED, MANIFEST, RAW
from kb.render import render

OVERRIDES = MANIFEST.parent / "overrides.json"

SEAL = re.compile(r"印鉴|[（(][^）)]*(?:朱|白|自)[^）)]*(?:方|长|楠|圆|椭)[^）)]*[）)]")
IMAGE_KINDS = [
    ("seal", SEAL),
    ("portrait", re.compile(r"像")),
    ("letter", re.compile(r"信札|书信|信封|致.+[信函札]|[函札]$")),
    ("colophon", re.compile(r"跋|题记")),
    ("book_page", re.compile(r"书影|一叶|旧藏《|宋本|递修本")),
    ("calligraphy", re.compile(r"楷书|行书|正书|对联|联|轴|扇|屏|匾|横披|诗《|自作诗|客坐私祝")),
    ("manuscript", re.compile(r"手稿|手迹|签名")),
    ("painting", re.compile(r"图（|绘")),
]


def apply_overrides(doc: dict, ov: dict) -> dict:
    for k, v in ov.items():
        if k == "meta":
            doc.setdefault("meta", {}).update(v)
        elif k.startswith("_"):
            continue
        else:
            doc[k] = v
    return doc


def image_entry(src: dict) -> dict:
    name = src["title_hint"]
    kind = next((k for k, pat in IMAGE_KINDS if pat.search(name)), "other")
    if src["parent_id"] and kind == "other":
        kind = "figure"
    if kind == "other" and re.search(r"[（(][\d\-、，, ]+[）)]$", name):
        kind = "seal"
    entry = {"id": src["id"], "title": name, "kind": kind, "raw_path": f"原始数据/{src['raw_path']}",
             "parent_id": src["parent_id"] or None, "origin": src["origin_name"]}
    if kind == "seal":
        m = re.match(r"^(?:印鉴-)?(.+?)(?:[（(]([^）)]*)[）)])?$", name)
        if m:
            entry["seal_text"] = m.group(1).replace("／", "/").replace("_", " ").replace("•", " ")
            if m.group(2):
                style = m.group(2)
                entry["seal_style"] = style
                entry["seal_color"] = "朱文" if "朱" in style else ("白文" if ("白" in style or "自" in style) else "")
    return entry


def build_images(rows: list[dict]) -> list[dict]:
    out = []
    img_dir = ASSETS / "images"
    thumb_dir = ASSETS / "images" / "thumbs"
    thumb_dir.mkdir(parents=True, exist_ok=True)
    for src in rows:
        if src["kind"] != "image":
            continue
        raw = RAW / src["raw_path"]
        ext = raw.suffix.lower()
        dest = img_dir / f"{src['id']}{ext}"
        if not dest.exists():
            shutil.copy2(raw, dest)
        thumb = thumb_dir / f"{src['id']}.jpg"
        with Image.open(raw) as im:
            w, h = im.size
            if not thumb.exists():
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[3])
                bg.thumbnail((480, 480))
                bg.save(thumb, quality=85)
        e = image_entry(src)
        e.update(file=f"assets/images/{dest.name}", thumb=f"assets/images/thumbs/{thumb.name}", width=w, height=h)
        out.append(e)
    return out


def main():
    rows = list(csv.DictReader(open(MANIFEST, encoding="utf-8-sig")))
    srcs = {r["id"]: r for r in rows}
    overrides = json.loads(OVERRIDES.read_text(encoding="utf-8")) if OVERRIDES.exists() else {}
    CORPUS.mkdir(parents=True, exist_ok=True)
    EXPORT.mkdir(parents=True, exist_ok=True)
    n = 0
    for p in sorted(EXTRACTED.glob("*.json")):
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc = apply_overrides(doc, overrides.get(doc["id"], {}))
        (CORPUS / f"{doc['id']}.md").write_text(render(doc, srcs[doc["id"]]), encoding="utf-8")
        n += 1
    images = build_images(rows)
    (EXPORT / "images.json").write_text(json.dumps(images, ensure_ascii=False, indent=1), encoding="utf-8")
    kinds = {}
    for e in images:
        kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    print(f"corpus: {n} markdown files; images: {len(images)} {kinds}")


if __name__ == "__main__":
    main()
