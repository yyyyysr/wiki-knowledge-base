"""Quick audit of PDF text layers to decide extraction strategy per file."""
import csv
import re
import sys
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "原始数据"
OUT = Path(__file__).resolve().parents[1] / "work" / "pdf_audit.csv"

CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
GARBLE = re.compile(r"[\ue000-\uf8ff\ufffd]")


def audit(path: Path) -> dict:
    doc = fitz.open(path)
    pages = doc.page_count
    chars = cjk = garble = img_pages = empty_pages = vertical_pages = 0
    for page in doc:
        text = page.get_text()
        n = len(text.strip())
        chars += n
        cjk += len(CJK.findall(text))
        garble += len(GARBLE.findall(text))
        if n < 30:
            empty_pages += 1
        area = page.rect.width * page.rect.height
        imgs = page.get_image_info()
        if any((i["bbox"][2] - i["bbox"][0]) * (i["bbox"][3] - i["bbox"][1]) > 0.6 * area for i in imgs):
            img_pages += 1
        lines = [l for b in page.get_text("dict")["blocks"] if b.get("type") == 0 for l in b["lines"]]
        if lines and sum(1 for l in lines if abs(l["dir"][0]) < 0.5) > 0.5 * len(lines):
            vertical_pages += 1
    meta = doc.metadata or {}
    return {
        "file": str(path.relative_to(RAW)),
        "pages": pages,
        "chars": chars,
        "chars_per_page": round(chars / max(pages, 1)),
        "cjk_ratio": round(cjk / max(chars, 1), 3),
        "garble": garble,
        "empty_pages": empty_pages,
        "fullpage_img_pages": img_pages,
        "vertical_pages": vertical_pages,
        "producer": (meta.get("producer") or "")[:40],
        "creator": (meta.get("creator") or "")[:40],
    }


def main():
    rows = []
    files = sorted(RAW.rglob("*.pdf"))
    for i, f in enumerate(files):
        try:
            rows.append(audit(f))
        except Exception as e:  # noqa: BLE001
            rows.append({"file": str(f.relative_to(RAW)), "pages": -1, "producer": str(e)[:40]})
        if i % 50 == 0:
            print(i, len(files), file=sys.stderr)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("written", OUT)


if __name__ == "__main__":
    main()
