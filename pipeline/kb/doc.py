"""Unified document model shared by every extractor.

A document is a dict::

    {
      "id": "cnki-0001", "title": str, "authors": [str], "abstract": str,
      "keywords": [str], "source_note": str, "meta": {...},
      "blocks": [Block, ...], "quality": {...}
    }

Each block::

    {"bid": "b0001", "type": BLOCK_TYPE, "text": str, "page": int|None,
     "level": int (headings), "inferred": bool, "asset": str (images)}
"""
from __future__ import annotations

import re

BLOCK_TYPES = {
    "heading", "paragraph", "note", "footnote", "reference", "caption",
    "image", "table", "verse", "source_note", "equation", "byline",
}
BODY_TYPES = {"heading", "paragraph", "verse", "table", "caption"}

AUTHOR_LINE = re.compile(r"^(?:作者|作\s*者|文|撰文|著)[：:/／]\s*(.+)$")
ABSTRACT = re.compile(r"^[【\[［〔]?\s*(?:内容)?(?:摘\s*要|提\s*要)\s*[】\]］〕]?[：:]?\s*(.*)$")
KEYWORDS = re.compile(r"^[【\[［〔]?\s*关\s*键\s*(?:词|字)\s*[】\]］〕]?[：:]?\s*(.*)$")
SOURCE_NOTE = re.compile(r"^(?:摘自|选自|原载|来源|出处|引自)[：:]?\s*(.+)$")
CLASS_LINE = re.compile(r"(?:中图分类号|中图法分类号|文献标(?:志|识)码|文章编号|DOI)\s*[］\]】]?\s*[：:]?")
NAME_ONLY = re.compile(r"^[\u4e00-\u9fff·]{2,4}(?:[\s、，,]+[\u4e00-\u9fff·]{2,4}){0,3}$")
NOTE_HEAD = re.compile(r"^[【〔\[［]?\s*(?:注\s*释|注|参考文献|说明|作者介绍|作者简介|附注|校记)\s*[】〕\]］]?$")
REF_HEAD = re.compile(r"^[【〔\[［]?\s*(?:参考文献|注释|注|附注)\s*[】〕\]］]?[：:]?$")
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"


def split_keywords(text: str) -> list[str]:
    parts = re.split(r"[；;，,、\s]+", text.strip())
    return [p for p in parts if p]


SURNAMES = set(
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖萧田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付傅方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤常温康施文牛樊葛邢安齐易乔伍庞颜倪庄聂章鲁岳翟殷詹申欧耿关兰焦俞左柳甘祝包宁尚符舒阮柯纪梅童凌毕单季裴霍涂成苗谷盛曲翁冉骆蓝路游辛靳管柴蒙鲍华喻祁蒲房滕屈饶解牟艾尤阳时穆农司卓古吉缪简车项连芦麦褚娄窦戚岑景党宫费卜冷晏席卫米柏宗瞿桂全佟应臧闵苟邬边卞姬师和仇栾隋商刁沙荣巫寇桑郎甄丛仲虞敖巩明佘池查麻苑迟邝封鄢竺权逯璩邸鄭張劉陳楊黃趙吳周徐孫馬朱胡郭何高林羅謝宋唐許韓馮鄧曹彭曾蕭田董袁潘蔣蔡葉蘇魏呂沈姚盧姜鍾譚陸範賈韋鄒孟熊秦邱尹薛閆段雷侯龍史陶黎賀顧毛郝龔邵萬錢嚴覃戴莫孔湯溫康施樊葛邢齊喬伍龐顏倪莊聶章魯岳翟詹歐耿關蘭焦俞柳甘祝寧尚舒阮柯紀梅凌畢單裴涂苗穀盛曲翁駱藍遊辛靳管柴鮑華喻蒲饒艾尤陽穆司卓吉繆簡車項連蘆麥婁竇戚岑黨宮費卜冷晏衛米柏宗瞿桂佟應臧閔鄔邊卞姬仇欒隋商刁沙榮巫寇桑郎甄叢仲虞敖鞏明佘池查麻苑遲鄺鄢竺權逯"
)
COMPOUND_SURNAMES = ("欧阳", "司马", "上官", "诸葛", "东方", "皇甫", "尉迟", "公孙", "慕容", "令狐", "歐陽", "司馬", "諸葛", "长孙", "宇文", "夏侯")
NOT_NAMES = {"版权声明", "摘要", "内容提要", "参考文献", "引言", "前言", "绪论", "目录", "致谢", "作者", "编者按", "关键词",
             "中国知网", "国家图书馆", "图书馆", "文献", "研究", "论文", "附录", "后记", "序言", "文献学"}


def plausible_name(s: str) -> bool:
    s = s.strip("·")
    if s in NOT_NAMES or not (2 <= len(s) <= 4):
        return False
    return s.startswith(COMPOUND_SURNAMES) or s[0] in SURNAMES


def split_authors(text: str) -> list[str]:
    text = re.sub(r"[（(][^）)]*[）)]", "", text)
    text = re.sub(r"[\d\*]+$", "", text.strip())
    parts = re.split(r"[\s、，,;；]+", text)
    return [p for p in parts if 1 < len(p) <= 12 and (not re.fullmatch(r"[\u4e00-\u9fff·]+", p) or plausible_name(p))]


def number_blocks(blocks: list[dict]) -> list[dict]:
    for i, b in enumerate(blocks, 1):
        b["bid"] = f"b{i:04d}"
    return blocks


def body_chars(doc: dict) -> int:
    return sum(len(b["text"]) for b in doc["blocks"] if b["type"] in BODY_TYPES)
