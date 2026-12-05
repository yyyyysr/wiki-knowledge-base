"""Rebuild everything downstream of MinerU, in order.

    python build.py            # inventory -> extract -> dedupe -> corpus -> index -> wiki stubs/index -> index again
    python build.py --from 4   # start at step 4

MinerU itself (s02a_mineru.py) is run separately through the ASCII venv junction.
"""
from __future__ import annotations

import argparse
import subprocess
import sys

STEPS = [
    ("清单", ["s01_inventory.py"]),
    ("抽取", ["s02_extract.py"]),
    ("去重", ["s03_dedupe.py"]),
    ("全文", ["s04_corpus.py"]),
    ("索引", ["s05_index.py"]),
    ("wiki 摘要存根", ["s06_wiki.py", "stubs"]),
    ("wiki 索引页", ["s06_wiki.py", "index"]),
    ("索引（含 wiki）", ["s05_index.py"]),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", type=int, default=1)
    args = ap.parse_args()
    for i, (name, cmd) in enumerate(STEPS, 1):
        if i < args.start:
            continue
        print(f"\n=== [{i}/{len(STEPS)}] {name}", flush=True)
        r = subprocess.run([sys.executable, *cmd])
        if r.returncode:
            sys.exit(f"step {i} ({name}) failed")


if __name__ == "__main__":
    main()
