from pathlib import Path

KB = Path(__file__).resolve().parents[2]
PROJECT = KB.parent
RAW = PROJECT / "原始数据"

DATA = KB / "data"
MANIFEST = DATA / "manifest" / "sources.csv"
EXTRACTED = DATA / "extracted"
MINERU_OUT = DATA / "mineru"
INDEX = DATA / "index"
EXPORT = DATA / "export"

CORPUS = KB / "corpus"
ASSETS = KB / "assets"
WIKI = KB / "wiki"

ORIGINS = {
    "傅增湘-知网": ("cnki", "中国知网"),
    "傅增湘-万方": ("wanfang", "万方数据"),
    "傅增湘-维普": ("vip", "维普资讯"),
    "傅增湘-图书": ("book", "图书摘录"),
    "傅增湘-其他网络资源": ("web", "其他网络资源"),
    "傅增湘-图像": ("img", "图像资料"),
}

DOC_EXTS = {".pdf", ".rtf"}
IMG_EXTS = {".png", ".jpg", ".jpeg"}
