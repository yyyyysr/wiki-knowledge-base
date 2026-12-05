"""Text normalisation and paragraph reconstruction for OCR'd / hard-wrapped Chinese text."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter

TERMINAL = set("。！？；…!?;")
CLOSERS = "”’」』）)】〕》\"'"
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"

ITEM_START = re.compile(
    r"^(?:"
    r"[【〔\[［][^】〕\]］]{1,12}[】〕\]］]"          # 【说明】 〔注释〕
    rf"|[{CIRCLED}]"                                  # ① note items
    r"|(?:按|案|又按|谨按|忠谟谨按|附记|附注|注|编者按|鹏按)[：:]"
    r"|摘自|来源[：:]|出处[：:]|作者[：:]|原载|选自|引自"
    r"|\d{3,4}\s+\S"                                  # 0697 妙法蓮華經
    r"|[（(]\d{1,2}[）)]"                              # (1)
    r"|\[\d{1,3}\]"                                    # [1] reference
    r"|《[^》]{1,40}》\s*(?:[一二三四五六七八九十百千\d]+卷|不分卷|[一二三四五六七八九十\d]+册)"  # catalogue entry
    r")"
)
HEADING = re.compile(
    r"^(?:"
    r"[一二三四五六七八九十百]+[、．.]\S"
    r"|[（(][一二三四五六七八九十]+[）)]\S"
    r"|第[一二三四五六七八九十百\d]+[章节部分篇回卷]"
    r"|\d{1,2}(?:\.\d{1,2}){0,2}[、．.\s]\s*\S"
    r"|[壹贰叁肆伍陆柒捌玖拾]+[、．]"
    r")"
)
OCR_FIXES = [
    (re.compile(r"贝[UＵ刂]"), "则"),
    (re.compile(r"(?<=[\u4e00-\u9fff])[’'](?=[\u4e00-\u9fff])"), ""),
]
CJK = r"\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003134f"
SPACE_BETWEEN_CJK = re.compile(rf"(?<=[{CJK}，。、；：！？“”《》（）])[ \t\u00a0]+(?=[{CJK}，。、；：！？“”《》（）])")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r", "").replace("\ufeff", "").replace("\u200b", "")
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C" or 0xE000 <= ord(ch) <= 0xF8FF)
    text = text.replace("\u3000", " ").replace("\u00a0", " ")
    for pat, rep in OCR_FIXES:
        text = pat.sub(rep, text)
    return text


def tidy_line(line: str) -> str:
    line = re.sub(r"[ \t]+", " ", line).strip()
    return SPACE_BETWEEN_CJK.sub("", line)


def _ends_terminal(line: str) -> bool:
    core = line.rstrip(CLOSERS + " ")
    return bool(core) and core[-1] in TERMINAL


def _width(line: str) -> float:
    """Visual width in CJK cells: ASCII letters/digits count as half."""
    return sum(0.5 if ord(c) < 0x2000 else 1.0 for c in line)


def estimate_wrap_width(lines: list[str]) -> float | None:
    cands = [round(_width(l)) for l in lines if len(l) >= 5 and not _ends_terminal(l)]
    if len(cands) < 2:
        return None
    counts = Counter(cands)
    near = {w: sum(counts[x] for x in (w - 1, w, w + 1)) for w in range(min(counts), max(counts) + 1)}
    best = max(near, key=lambda w: (near[w], w))
    if best <= 70 and near[best] >= 3 and near[best] >= 0.3 * len(cands):
        return float(best)
    return None


def is_heading(line: str, wrap: float | None) -> bool:
    if len(line) > 40 or _ends_terminal(line) or line.endswith(("，", "、", "：")):
        return False
    if HEADING.match(line):
        return True
    return False


def join_lines(a: str, b: str) -> str:
    if a and b and re.match(r"[A-Za-z0-9]", a[-1]) and re.match(r"[A-Za-z0-9]", b[0]):
        if a.endswith("-"):
            return a[:-1] + b
        return a + " " + b
    return a + b


def reflow(raw_lines: list[str], hints: list[bool] | None = None, title_first: bool = True) -> list[dict]:
    """Rebuild paragraphs from hard-wrapped lines.

    ``hints`` flags lines whose formatting (bold / larger font) marks them as
    headings. With ``title_first`` the first non-empty line always stands alone.
    Returns a list of ``{"type": "paragraph"|"heading", "text": str, "lines": int}``.
    """
    lines = [tidy_line(normalize(l)) for l in raw_lines]
    hints = list(hints) if hints else [False] * len(lines)
    if title_first:
        first = next((i for i, l in enumerate(lines) if l), None)
        if first is not None:
            hints[first] = True
    # A line that opens with sentence punctuation is a typesetting artefact:
    # the punctuation belongs to the end of the previous line.
    for i in range(1, len(lines)):
        m = re.match(r"^([。，、；：！？]+)(.*)$", lines[i])
        if m and lines[i - 1]:
            lines[i - 1] += m.group(1)
            lines[i] = m.group(2).strip()
    body = [l for l in lines if l]
    wrap = estimate_wrap_width(body)
    out: list[dict] = []
    cur: list[str] = []

    def flush():
        if cur:
            text = ""
            for piece in cur:
                text = join_lines(text, piece)
            out.append({"type": "paragraph", "text": text, "lines": len(cur)})
            cur.clear()

    for i, line in enumerate(lines):
        if not line:
            flush()
            continue
        if hints[i] and len(line) <= 60:
            flush()
            out.append({"type": "heading", "text": line, "lines": 1, "hinted": True})
            continue
        if cur and ITEM_START.match(line):
            flush()
        if is_heading(line, wrap) and (not cur or _ends_terminal(cur[-1]) or len(cur[-1]) < (wrap or 99) - 2):
            flush()
            out.append({"type": "heading", "text": line, "lines": 1})
            continue
        if re.fullmatch(r"[（(【〔][^（()）]{1,30}[）)】〕]", line):
            flush()
            out.append({"type": "paragraph", "text": line, "lines": 1})
            continue
        cur.append(line)
        w = _width(line)
        if line.endswith(("，", "、", ",")):
            continue
        if wrap is None or w > wrap * 1.6:
            if _ends_terminal(line) or (len(line) <= 30 and not line.endswith(("，", "、"))):
                flush()
            continue
        full = w >= wrap - 2.5
        if full:
            continue
        if _ends_terminal(line) or line.rstrip(CLOSERS).endswith(("：", ":")):
            flush()
        elif w < wrap * 0.6:
            flush()
    flush()
    final = []
    for p in out:
        if p["type"] == "paragraph" and len(p["text"]) > 900:
            for piece in split_long_paragraph(p["text"]):
                final.append({"type": "paragraph", "text": piece, "lines": 0, "inferred": True})
        else:
            final.append(p)
    return final


SENT_END = re.compile(r"(?<=[。！？])(?![”’」』）)])|(?<=[。！？][”’」』）)])")
TOPIC_START = re.compile(
    r"^(?:\d{4}年|[一二三四五六七八九十]+、|此后|其后|后来|此外|另外|同时|总之|综上|因此|所以|然而|但是|不过|又如|再如|例如|如|据|按|至于|关于|傅增湘|傅氏|先生|张元济|民国|光绪|宣统|清|明|宋|元)"
)


def split_long_paragraph(text: str, target: int = 380, hard_max: int = 900) -> list[str]:
    """Split a run-on paragraph (whole article on one line) at sentence boundaries.

    Prefers boundaries where the next sentence opens with a topic marker
    (a year, an enumerator, a discourse connective) once ``target`` is reached.
    """
    if len(text) <= hard_max:
        return [text]
    sents = [s for s in SENT_END.split(text) if s]
    paras, cur = [], ""
    for i, s in enumerate(sents):
        if cur and len(cur) >= target:
            nxt_topic = bool(TOPIC_START.match(s))
            if nxt_topic or len(cur) + len(s) > hard_max:
                paras.append(cur)
                cur = ""
        cur += s
    if cur:
        if paras and len(cur) < target * 0.35:
            paras[-1] += cur
        else:
            paras.append(cur)
    return paras
