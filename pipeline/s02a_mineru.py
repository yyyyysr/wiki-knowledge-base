"""Run MinerU over every PDF in the manifest (resumable).

PDFs are staged under ASCII names (<id>.pdf) because the local VLM backend
cannot open non-ASCII Windows paths. Text-layer PDFs use ``--ocr-mode txt``
(layout model for reading order, characters from the PDF text layer); scans
use ``--ocr-mode ocr`` with the standard tier (VLM OCR). ``--mode fallback``
re-runs OCR for text-layer PDFs whose extracted text is garbage (broken font
mapping, CJK share below 0.3); results go to data/mineru/<id>__ocr and are
preferred by s02_extract. ``--mode reocr`` does the same for PDFs whose text
layer is an old OCR layer over a page scan (manifest ``text_layer=ocr_layer``),
which carries recognition errors such as 百衲本→百初本 and dropped digits.

The llama.cpp VLM runtime also fails when its own binaries live under a
non-ASCII path, so run this script through an ASCII junction to the venv:

    New-Item -ItemType Junction -Path C:\\Users\\<you>\\kb_venv -Target <knowledge_base>\\.venv
    C:\\Users\\<you>\\kb_venv\\Scripts\\python s02a_mineru.py [--mode txt|ocr] [--limit N]
"""
from __future__ import annotations

import argparse
import csv
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from kb.config import DATA, MANIFEST, MINERU_OUT, RAW
from kb.mineru_doc import cjk_ratio

WORK = Path(os.environ.get("KB_MINERU_WORK", Path(os.environ.get("TEMP", "C:/Temp")) / "kb_mineru"))
STAGE = WORK / "in"
ZIP_TMP = WORK / "out"
ZIPS = DATA / "mineru_zip"
MODES = {"txt": ("mineru_txt", "basic"), "ocr": ("mineru_ocr", "standard"),
         "fallback": ("mineru_txt", "standard"), "reocr": ("mineru_txt", "standard")}
REOCR_MODES = ("fallback", "reocr")
BATCH = int(os.environ.get("KB_MINERU_BATCH", 12))


def stage(src: dict, mode: str) -> Path:
    dest = STAGE / mode / f"{src['id']}.pdf"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        try:
            os.link(RAW / src["raw_path"], dest)
        except OSError:
            shutil.copy2(RAW / src["raw_path"], dest)
    return dest


GARBLED_BELOW = 0.3


def unpack(sid: str, mode: str) -> bool:
    z = ZIPS / mode / f"{sid}.zip"
    if not z.exists():
        return False
    out = MINERU_OUT / (f"{sid}__ocr" if mode in REOCR_MODES else sid)
    if not (out / "structured_content.json").exists():
        out.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(z) as fh:
            fh.extractall(out)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=list(MODES), action="append")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--shard", default="0/1", help="i/n: process every n-th PDF starting at i (parallel workers)")
    ap.add_argument("--ids", nargs="*", help="only these source ids (priority run)")
    args = ap.parse_args()
    shard_i, shard_n = map(int, args.shard.split("/"))
    modes = args.mode or ["txt", "ocr"]
    rows = list(csv.DictReader(open(MANIFEST, encoding="utf-8-sig")))
    launcher = [sys.executable, "-c", "import sys; from mineru.kit.main import main; sys.argv[0] = 'mineru-kit'; main()"]
    env = dict(os.environ, MINERU_MODEL_SOURCE="modelscope", PYTHONIOENCODING="utf-8")
    for mode in modes:
        strategy, tier = MODES[mode]
        todo = []
        candidates = [r for r in rows if r["strategy"] == strategy and (not args.ids or r["id"] in args.ids)]
        for k, src in enumerate(candidates):
            if k % shard_n != shard_i:
                continue
            if mode == "fallback":
                txt_out = MINERU_OUT / src["id"]
                if not (txt_out / "structured_content.json").exists() or cjk_ratio(txt_out) >= GARBLED_BELOW:
                    continue
            if mode == "reocr":
                if src.get("text_layer") != "ocr_layer" or (MINERU_OUT / f"{src['id']}__ocr" / "structured_content.json").exists():
                    continue
            if unpack(src["id"], mode):
                continue
            todo.append(stage(src, mode))
        if args.limit:
            todo = todo[: args.limit]
        print(f"[{mode}] {len(todo)} PDFs to parse", flush=True)
        (ZIPS / mode).mkdir(parents=True, exist_ok=True)
        (ZIP_TMP / mode).mkdir(parents=True, exist_ok=True)
        for i in range(0, len(todo), BATCH):
            batch = todo[i:i + BATCH]
            batch = [p for p in batch if not (ZIPS / mode / f"{p.stem}.zip").exists()
                     and not (ZIP_TMP / mode / f"{p.stem}.zip").exists()]
            if not batch:
                continue
            cmd = [*launcher, "parse", *map(str, batch), "-o", str(ZIP_TMP / mode),
                   "--tier", tier, "--ocr-mode", "ocr" if mode in REOCR_MODES else mode, "--format", "zip"]
            subprocess.run(cmd, env=env, check=False, cwd=str(WORK))
            for p in batch:
                tmp = ZIP_TMP / mode / f"{p.stem}.zip"
                if tmp.exists():
                    shutil.move(str(tmp), ZIPS / mode / tmp.name)
                ok = unpack(p.stem, mode)
                print(f"  {p.stem}: {'ok' if ok else 'FAILED'}", flush=True)


if __name__ == "__main__":
    main()
