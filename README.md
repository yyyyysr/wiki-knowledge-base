# 傅增湘知识库（wiki-knowledge-base）

围绕近代藏书家傅增湘（1872—1949）整理的知识库：把论文、图书摘录、网络文章与图像整理成三层结构——**原始资料**（只读）→ **整理全文**（逐段可引用）→ **LLM Wiki**（人物、书籍、事件、故事、疑案等互相链接、每句带出处的页面），并生成全文检索、向量与前端导出数据。组织方式参照 Karpathy 的 [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) 与 [nashsu/llm_wiki](https://github.com/nashsu/llm_wiki)。

它是网站 [fuzengxiang-web](https://github.com/yyyyysr/fuzengxiang-web)（书魂永不散藏园 · 傅增湘藏书家智能体）的数据层：网站仓库的 `kb/` 是本仓库中运行时需要的部分，由其 `scripts/sync_kb.py` 从这里同步。

## 规模

| 内容 | 数量 |
| --- | --- |
| 文献（去重后主本） | 471 篇（397 篇），知网 / 万方 / 维普论文、图书摘录、网络文章 |
| 图像 | 印鉴、书法、信札、题跋、书影、肖像及文献插图 |
| wiki 页面 | 约 530 页：人物 44、事件 30、重点故事 10、疑案 5、书籍 10、机构 7、地点 6、著述项目 5、网站玩法 11、文献摘要 397 |
| 检索 | 9024 个检索块（FTS5 trigram），约 9500 条向量（bge-small-zh，512 维） |

## 本仓库包含 / 不包含

- 包含：`corpus/`、`wiki/`、`assets/`、`data/manifest`、`data/extracted`、`data/index`（含 `kb.sqlite`、`chunks.jsonl`、`embeddings.npy`、ONNX 查询编码器）、`data/export`、`pipeline/`。
- 不包含：原始 PDF / RTF / 图片原件（`../原始数据/`，体积大且涉及版权）；MinerU 中间输出 `data/mineru*`（可由 `s02a_mineru.py` 从原始资料重新生成，其结果已保存在 `data/extracted`）；Python 虚拟环境。

## 使用

```bash
git clone https://github.com/yyyyysr/wiki-knowledge-base.git
cd wiki-knowledge-base
python -m venv .venv && . .venv/bin/activate      # Windows：.venv\Scripts\activate
pip install -r pipeline/requirements.txt
cd pipeline
python kb_search.py 扬子法言 赵万里                  # 全文检索原文段落
python s05_index.py && python s06_wiki.py index    # 修改 wiki 后重建索引与导出
python s06_wiki.py lint                            # wiki 体检
```

- 浏览 wiki：用 Obsidian 打开本仓库根目录即可（双链 `[[页面]]`、`[[cnki-0130#^b0045]]` 段落引用）。
- 给网站使用：在网站仓库中执行 `python scripts/sync_kb.py --src <本仓库路径>`，或在网站 `.env` 中设置 `KB_ROOT=<本仓库路径>` 直接读取。
- 修改 wiki 前先读 `wiki/AGENTS.md`（维护规范）。

## 目录

```text
├── corpus/                 整理全文：每篇一份 Markdown（frontmatter + 分段正文，段落锚点 ^b0001，页码注释 <!-- p.3 -->）
├── wiki/                   LLM 维护的 wiki（Obsidian 兼容）
│   ├── AGENTS.md           维护规范（schema）：页面类型、frontmatter、引用格式、网站读取的固定小节、ingest/query/lint 流程
│   ├── purpose.md  overview.md  timeline.md  index.md  log.md
│   ├── people/ books/ works/ places/ orgs/ events/ concepts/
│   ├── stories/            藏园故事：10 个重点故事（情节、故事全文、故事里的人、史料小注）
│   ├── cases/              史料侦探：5 个疑案（案情、史料卡、结论）
│   ├── guide/              网站各栏目的玩法说明（供小傅回答“怎么用”）
│   └── sources/            每篇主本文献的摘要页 src-<doc_id>.md
├── assets/                 图片：images/（原图 + thumbs/ 缩略图）、<doc_id>/（PDF 内插图）
├── data/
│   ├── manifest/           sources.csv（资料清单，稳定 id）、dedup.json（重复组）、overrides.json（人工校订元数据）、anchor_snapshot.json
│   ├── extracted/          统一文档模型 JSON（抽取结果）
│   ├── index/              kb.sqlite（全文检索）、chunks.jsonl（检索块）、embeddings.npy 与 onnx/（向量与查询编码器）
│   └── export/             前端用 JSON：documents.json、docs/<id>.json、images.json、wiki/*.json
└── pipeline/               处理脚本（requirements.txt 为依赖）
```

## 资料 id

`cnki-0049`（知网）、`wanfang-0003`（万方）、`vip-0010`（维普）、`book-0012`（图书摘录 RTF）、`web-0016`（网络文章 RTF）、`img-0040`（图像）。id 一经分配不变，新增资料只会追加编号。

## 重建

```powershell
cd pipeline
python s01_inventory.py                 # 清单（新增资料后运行）
# MinerU 解析 PDF：必须经由 ASCII 路径的 venv 联接运行（llama.cpp 不支持中文路径）
New-Item -ItemType Junction -Path $HOME\kb_venv -Target ..\.venv
& $HOME\kb_venv\Scripts\python.exe s02a_mineru.py                    # txt 模式 + 扫描件 OCR，可断点续跑；--shard 0/2 可并行
& $HOME\kb_venv\Scripts\python.exe s02a_mineru.py --mode fallback    # 文字层乱码的 PDF 自动改走 OCR
& $HOME\kb_venv\Scripts\python.exe s02a_mineru.py --mode reocr       # 旧 OCR 文字层（整页扫描图 + 隐藏文字）重新识别
python s06_wiki.py snapshot             # 改动抽取前先记录 wiki 引用的段落；重新抽取后 python s06_wiki.py remap 校正锚点
python build.py --from 2                # 抽取 → 去重 → 全文 → 索引 → wiki 存根/索引 → 索引
..\.venv\Scripts\python s07_embed.py    # 可选：向量
python s06_wiki.py lint                 # wiki 体检
```

base 环境需要 `pymupdf opencc-python-reimplemented pyyaml pillow`；`.venv` 里装有 MinerU（GPU 版 torch）与 sentence-transformers。

## 处理方式

| 资料 | 工具 | 说明 |
| --- | --- | --- |
| 有文字层的 PDF | MinerU 4（`--ocr-mode txt`，basic 档） | 版面模型恢复阅读顺序、标题、脚注、参考文献、跨栏跨页段落；文字取自 PDF 文字层，不重新 OCR |
| 无文字层的扫描件（41 份） | MinerU 4（`--ocr-mode ocr`，standard 档，VLM） | 大公报剪报、拍卖图录、扫描论文 |
| 文字层乱码的 PDF | 自动检测（正文汉字占比 < 0.3）后 OCR 回退 | 如《傅增湘年谱》字体映射损坏 |
| 旧 OCR 文字层的 PDF（152 份，1528 页） | MinerU 4 VLM 重新 OCR | 知网扫描件自带的旧 OCR 层错字多、丢数字，已全部替换；清单 `text_layer=ocr_layer` |
| RTF | 自写解析器 + 段落重排 | 自适应估计换行宽度，把书页 OCR 的硬换行拼回段落；整篇一行的文本按句子与话题标记重新分段（标注 `inferred`） |
| 图片 | 目录化 | 按文件名归类为印鉴、书法、信札、书影、肖像、题跋等，解析印文与朱白文，生成缩略图 |

抽取后统一处理：去除页眉页脚、水印与版权行；识别题名、作者、单位、摘要、关键词、分类号；从页眉页脚提取刊名、年期、页码，生成 GB/T 7714 引文；繁简混排保留原字形。

## 给网站用

- `data/export/documents.json`：文献目录（题名、作者、出处、引文、摘要、关键词、主本／副本）。
- `data/export/docs/<id>.json`：单篇渲染数据（元数据 + 段落块，块带 `bid` 与 PDF 页码）。或直接渲染 `corpus/<id>.md`。
- `data/export/images.json`：图像目录。
- `data/export/wiki/`：`pages.json`（全部 wiki 页，含正文 Markdown、出链、反链、被提及的文献）、`graph.json`（人物与书籍关系图谱，边带关系类型、日期、证据）、`timeline.json`（年谱，含主题筛选、证据层级、争议标记）、`people.json`、`books.json`、`stories.json`、`cases.json` 等。
- wiki 正文中的 `[[cnki-0130#^b0045|过往繫年 p.6]]` 指向 `corpus/cnki-0130.md` 中块 `b0045`，前端可解析为“查看出处”。

## 给 RAG 用

- `data/index/kb.sqlite`：`documents`、`blocks`、`chunks`、`wiki_pages`、`wiki_links`、`mentions`，以及 FTS5 trigram 全文索引 `chunks_fts`、`wiki_fts`（检索文本已繁转简）。
- `data/index/chunks.jsonl`：按段落与标题切分的检索块，目标 500 字、上限 900 字，不在段内断开；每块带标题路径、段落块号、页码范围、引文和 `embed_text`。注释、参考文献单独成块；重复副本不建块。
- 检索：`python pipeline/kb_search.py 扬子法言 赵万里`；加 `--semantic`（在 `.venv` 中）为关键词 + 向量的混合检索。

## 维护 wiki

按 `wiki/AGENTS.md` 操作。新资料：放入 `原始数据/` → 重建 → 对新文献执行 ingest（写摘要页、更新实体页、追加 log）→ `s06_wiki.py index` → `lint`。

## 已知问题

- 旧 OCR 文字层已全部重新识别（`quality.ocr_fallback` 注明）。OCR 文本仍可能有个别误字，重要引文上线前对照原页。题名一律采用文件名（少数原生文字层的标题字形映射有误）。各篇质量信息见 frontmatter 的 `quality` 字段：`pdf` 原生 209 篇、`ocr` 194 篇、`rtf` 68 篇。
- 部分生僻字在 PDF 中使用私有区字形，txt 模式下会缺字，已替换为 `〓` 并计数（`quality.pua_replaced`）。
- 网络文章、图书摘录的作者与出处靠规则解析，个别已在 `data/manifest/overrides.json` 人工校订。
