"""Minimal RTF reader for the macOS Cocoa RTF files in the corpus.

Returns a list of raw lines (one per RTF paragraph break), each annotated with
whether it was bold and its font size, so later stages can detect headings.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SKIP_DESTINATIONS = {
    "fonttbl", "colortbl", "expandedcolortbl", "stylesheet", "info", "pict",
    "listtable", "listoverridetable", "generator", "themedata", "colorschememapping",
    "latentstyles", "datastore", "xmlnstbl", "rsidtbl", "NeXTGraphic",
}
CHARSET_CODEC = {0: "cp1252", 134: "gbk", 136: "big5", 128: "cp932", 77: "mac_roman"}

TOKEN = re.compile(
    r"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|([^\\{}\r\n]+)|(\r?\n)"
)


@dataclass
class Line:
    text: str
    bold: bool = False
    size: float = 12.0


@dataclass
class _State:
    skip: bool = False
    bold: bool = False
    size: float = 12.0
    font: int = 0
    uc: int = 1


@dataclass
class _Doc:
    lines: list[Line] = field(default_factory=list)
    buf: list[str] = field(default_factory=list)
    bold_chars: int = 0
    sizes: dict[float, int] = field(default_factory=dict)

    def put(self, s: str, st: _State) -> None:
        if not s:
            return
        self.buf.append(s)
        n = len(s.strip())
        if st.bold:
            self.bold_chars += n
        self.sizes[st.size] = self.sizes.get(st.size, 0) + n

    def flush(self) -> None:
        text = "".join(self.buf)
        text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
        total = sum(self.sizes.values())
        size = max(self.sizes, key=self.sizes.get) if self.sizes else 12.0
        bold = total > 0 and self.bold_chars >= 0.6 * total
        self.lines.append(Line(text=text, bold=bold, size=size))
        self.buf, self.bold_chars, self.sizes = [], 0, {}


def _font_charsets(rtf: str) -> dict[int, int]:
    table = {}
    m = re.search(r"\{\\fonttbl(.*?)\}\s*(?:\{\\colortbl|\{\\\*|\\)", rtf, re.S)
    if m:
        for f, cs in re.findall(r"\\f(\d+)[^;]*?\\fcharset(\d+)", m.group(1)):
            table[int(f)] = int(cs)
    return table


def read_rtf(raw: bytes) -> list[Line]:
    rtf = raw.decode("latin-1")
    charsets = _font_charsets(rtf)
    default_cp = "gbk" if "\\ansicpg936" in rtf else "cp1252"
    doc = _Doc()
    stack: list[_State] = []
    st = _State()
    pending_skip = 0  # chars to skip after \uN
    hexbuf = bytearray()

    def flush_hex():
        nonlocal hexbuf
        if hexbuf:
            codec = CHARSET_CODEC.get(charsets.get(st.font, -1), default_cp)
            doc.put(hexbuf.decode(codec, errors="replace"), st)
            hexbuf = bytearray()

    first_in_group = False
    for m in TOKEN.finditer(rtf):
        word, arg, hexch, sym, brace, text, nl = m.groups()
        if hexch is None:
            flush_hex()
        if brace == "{":
            stack.append(_State(st.skip, st.bold, st.size, st.font, st.uc))
            first_in_group = True
            continue
        if brace == "}":
            st = stack.pop() if stack else _State()
            first_in_group = False
            continue
        was_first = first_in_group
        first_in_group = False
        if sym == "*":
            st.skip = True
            continue
        if word:
            if was_first and word in SKIP_DESTINATIONS:
                st.skip = True
                continue
            if word == "u" and arg is not None:
                code = int(arg)
                if code < 0:
                    code += 65536
                if not st.skip:
                    doc.put(chr(code), st)
                pending_skip = st.uc
                continue
            if word == "uc":
                st.uc = int(arg or 1)
            elif word == "b":
                st.bold = arg != "0"
            elif word == "fs":
                st.size = int(arg or 24) / 2
            elif word == "f":
                st.font = int(arg or 0)
            elif word in ("par", "line") and not st.skip:
                doc.flush()
            elif word == "tab" and not st.skip:
                doc.put("\t", st)
            elif word == "plain":
                st.bold, st.size = False, 12.0
            elif word == "attachment":
                st.skip = True
            continue
        if hexch is not None:
            if pending_skip:
                pending_skip -= 1
                continue
            if not st.skip:
                hexbuf.append(int(hexch, 16))
            continue
        if sym is not None:
            if sym in "\n\r":
                if not st.skip:
                    doc.flush()
            elif sym in "\\{}" and not st.skip:
                doc.put(sym, st)
            elif sym == "~" and not st.skip:
                doc.put("\u00a0", st)
            continue
        if text:
            if pending_skip:
                drop = min(pending_skip, len(text))
                text = text[drop:]
                pending_skip -= drop
            if not st.skip:
                doc.put(text, st)
            continue
    flush_hex()
    doc.flush()
    return [Line(l.text.replace("\ufffc", ""), l.bold, l.size) for l in doc.lines]
