"""Extract every source into the unified JSON model (data/extracted/<id>.json).

- rtf        -> kb.rtf_doc (reflow of hard-wrapped / run-on text)
- mineru_txt -> MinerU output (text layer kept, layout model for reading order)
- mineru_ocr -> MinerU output (OCR)
- catalog    -> image catalogue entry (handled in s04_images)

Usage: python s02_extract.py [--only rtf|pdf] [ids...]
"""
from __future__ import annotations

import argparse
import csv
import json

from kb.config import EXTRACTED, MANIFEST, MINERU_OUT, RAW
from kb import mineru_doc, rtf_doc


def load_manifest():
    with MANIFEST.open(encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["rtf", "pdf"])
    ap.add_argument("ids", nargs="*")
    args = ap.parse_args()
    EXTRACTED.mkdir(parents=True, exist_ok=True)
    done = missing = 0
    for src in load_manifest():
        if args.ids and src["id"] not in args.ids:
            continue
        strategy = src["strategy"]
        if strategy == "rtf" and args.only in (None, "rtf"):
            doc = rtf_doc.build(src["id"], src["title_hint"], (RAW / src["raw_path"]).read_bytes())
        elif strategy.startswith("mineru") and args.only in (None, "pdf"):
            mode = "ocr" if strategy == "mineru_ocr" else "txt"
            out_dir = MINERU_OUT / src["id"]
            fallback = MINERU_OUT / f"{src['id']}__ocr"
            if mineru_doc.find_content_list(fallback):
                out_dir, mode = fallback, "ocr"
            if not mineru_doc.find_content_list(out_dir):
                missing += 1
                continue
            doc = mineru_doc.build(src, out_dir, mode)
            if out_dir == fallback:
                doc["quality"]["ocr_fallback"] = (
                    "old OCR text layer replaced by MinerU VLM OCR" if src.get("text_layer") == "ocr_layer"
                    else "text layer unusable (broken font mapping); re-OCR'd")
            elif mode == "txt":
                if src.get("text_layer") == "ocr_layer":
                    doc["quality"]["text_layer"] = "pdf-ocr-layer"
                if mineru_doc.cjk_ratio(out_dir) < 0.3:
                    doc["quality"]["garbled_text_layer"] = True
        else:
            continue
        (EXTRACTED / f"{src['id']}.json").write_text(
            json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        done += 1
    print(f"extracted {done} documents; {missing} PDFs still lack MinerU output")


if __name__ == "__main__":
    main()
