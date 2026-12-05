"""Build / update the source manifest.

Every raw file gets a stable id (``cnki-0001`` ...). Ids already present in the
manifest are kept, new files get the next free number, so re-running after new
material is added never renumbers existing sources.
"""
from __future__ import annotations

import csv
import hashlib
import re
import unicodedata

import fitz

from kb.config import DOC_EXTS, IMG_EXTS, MANIFEST, ORIGINS, RAW

FIELDS = [
    "id", "origin", "origin_name", "kind", "strategy", "text_layer", "raw_path", "title_hint",
    "parent_id", "pages", "text_chars", "sha256", "bytes",
]
CNKI_HASH_NAME = re.compile(r"_[0-9A-F]{32}$")


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def title_hint(path) -> str:
    stem = path.parent.stem if path.name == "TXT.rtf" else path.stem
    stem = unicodedata.normalize("NFC", stem)
    stem = CNKI_HASH_NAME.sub("", stem)
    stem = re.sub(r"[_\s]+$", "", stem)
    return re.sub(r"\s+", " ", stem).strip()


def pdf_profile(path):
    """Pages, text chars, near-empty pages, and pages that are one full-page scan image."""
    doc = fitz.open(path)
    chars, scanned = [], 0
    for page in doc:
        chars.append(len(page.get_text().strip()))
        area = page.rect.width * page.rect.height
        if any((i["bbox"][2] - i["bbox"][0]) * (i["bbox"][3] - i["bbox"][1]) > 0.6 * area
               for i in page.get_image_info()):
            scanned += 1
    empty = sum(1 for c in chars if c < 30)
    return doc.page_count, sum(chars), empty, scanned


def classify(path):
    ext = path.suffix.lower()
    if ext == ".rtf":
        return "rtf", "rtf", "rtf", 0, 0
    if ext in IMG_EXTS:
        return "image", "catalog", "", 0, 0
    try:
        pages, chars, empty, scanned = pdf_profile(path)
    except (fitz.EmptyFileError, fitz.FileDataError, RuntimeError):
        return "broken", "skip", "", 0, 0
    if empty >= max(1, pages * 0.5):
        return "pdf_scan", "mineru_ocr", "none", pages, chars
    # A scanned page image carrying an invisible text layer = an old OCR layer (CNKI scans).
    layer = "ocr_layer" if scanned >= max(1, pages * 0.5) else "native"
    return "pdf_text", "mineru_txt", layer, pages, chars


def main():
    existing = {}
    if MANIFEST.exists():
        with MANIFEST.open(encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                existing[row["raw_path"]] = row
    counters = {}
    for row in existing.values():
        prefix, num = row["id"].rsplit("-", 1)
        counters[prefix] = max(counters.get(prefix, 0), int(num))

    rows = []
    files = sorted(
        p for p in RAW.rglob("*")
        if p.is_file() and p.suffix.lower() in DOC_EXTS | IMG_EXTS
    )
    for path in files:
        rel = path.relative_to(RAW).as_posix()
        top = rel.split("/", 1)[0]
        origin, origin_name = ORIGINS[top]
        kind, strategy, layer, pages, chars = classify(path)
        old = existing.get(rel)
        if old:
            sid = old["id"]
        else:
            counters[origin] = counters.get(origin, 0) + 1
            sid = f"{origin}-{counters[origin]:04d}"
        rows.append({
            "id": sid, "origin": origin, "origin_name": origin_name, "kind": kind,
            "strategy": strategy, "text_layer": layer, "raw_path": rel, "title_hint": title_hint(path),
            "parent_id": "", "pages": pages, "text_chars": chars,
            "sha256": sha256(path), "bytes": path.stat().st_size,
        })

    # Images that sit inside an article folder are figures of that article.
    by_dir = {}
    for r in rows:
        if r["kind"] == "rtf":
            by_dir.setdefault(r["raw_path"].rsplit("/", 1)[0], r["id"])
    for r in rows:
        if r["kind"] == "image":
            folder = r["raw_path"].rsplit("/", 1)[0]
            if folder.count("/") >= 1 and folder in by_dir:
                r["parent_id"] = by_dir[folder]

    rows.sort(key=lambda r: (r["origin"], int(r["id"].rsplit("-", 1)[1])))
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    stats = {}
    for r in rows:
        stats[r["strategy"]] = stats.get(r["strategy"], 0) + 1
    print(f"{len(rows)} sources -> {MANIFEST}")
    print(stats)


if __name__ == "__main__":
    main()
