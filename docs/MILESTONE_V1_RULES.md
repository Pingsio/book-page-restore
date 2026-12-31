# 实际工作初版规则 v1.0 · 完整事实与规则基线

> 里程碑：2026-12-29，实验阶段结项，进入实际工作初版。
> 首读入口：`README.md`。本文件是全部「已确认正确事物」的压缩与固化，供新会话/另一个 AI 无说明继承。
> 后续实际册次的校验结果、偏差与修订**追加到本文件**，不另起炉灶。

---

## 0. 状态定义

- **实验阶段（已完成）**：模式选型、数据链路、确定性还原规则、字体选型、HTML 对照与 PDF 视觉验证。
- **实际工作初版 v1.0（当前生效）**：以本文件规则处理新册次，并在实际工作中继续校验方案；规则修订必须记录版本、原因与样本。
- **唯一验收样册**：`E:/F/资料库/摘译/摘译  外国哲学历史经济  1975第4期 (上海外国哲学历史经济著作编译组编) (z-lib.org).pdf`（10 页纯扫描、无文字层，SHA256 记于 `exp_full_zhaiyi1975_4/full_ocr.json`）。

## 1. 目标与不可动摇的边界

1. **页级 1:1 确定性还原**：一页原图 ↔ 一页处理页；原页多少行、每行多少字、内容顺序完全对应；全书统一规则，不逐页自适应、不跨页合并。
2. **模型边界**：MinerU 自带能力全开——Layout、VLM、OCR det/rec、seal、Table、MFR 均属扫描阶段本身，**一个不砍**（`--tier standard --ocr-mode ocr --format zip`，`disable_image_analysis=false`）。「无 AI 模型处理」只约束扫描之后**不叠加新模型**做纠错、段落合并或语义重排；还原只用确定性程序规则。
3. **扫描坐标用途**：仅用于跨源对齐、行类判定与溯源锚点，**绝不作为排版位置标准**。原书规则（版心、字号、行距、缩进、页码固定位）由全书原生数据一次标定。
4. **溯源**：唯一目的是「阅读成品时怀疑某个字错了，能方便跳到原扫描件对应位置核对」。点击还原行 → 在原页高亮对应 OCR quad。轻量、零额外模型、不建复杂证据链。
5. **不改原始数据**：零纠错、零剔噪、零删字；OCR 原文与还原文本逐字 1:1。

## 2. 环境与硬约束

| 项 | 值 |
|---|---|
| 源库 | `E:/F/资料库`（**只读**，不得写回） |
| 运行环境 | `E:/F/_runtime`（纯 ASCII 路径），`mineru-venv/Scripts/python.exe` |
| 工作区 | `E:/F/_lab`（唯一可写工程区）；C 盘禁建工程文件 |
| 旧区 | `_legacy` 冻结、不继承；任务书、`资料库_文本化` 规则仅参考 |
| 子进程 | 统一 `python -I`，绕开宿主 `sitecustomize` 的 safe-delete 阈值（否则打断 lmdeploy 进程池） |
| 环境注入 | `tools/lab_common.py:setup_env()` 设 `MINERU_CONFIG=E:/F/_lab/config/mineru.yaml`、`TMP/TEMP=E:/F/_runtime/tmp`、模型缓存路径、DLL 目录 |
| MinerU 版本 | 4.4.6，本地模型 `E:/F/_runtime/models/MinerU-4_models_onnx` |

已知性能背景（档位选型依据，非现行规则）：flash 约 0.95–1.01s/page、3.3–4.2GB；standard 约 2.27s/page、14.1GB；两者布局信号高度一致，但 standard 才保留 Table/MFR/VLM 完整结构化能力，故实际工作一律 standard。MinerU 分类是 OCR 后副产品，不是事前预分类。

## 3. 数据契约

### 3.1 上游输出
`tools/run_exp.py` 调用 `mineru_cmd()` → `runs/<run_id>/raw/*.zip` → 解压到 `runs/<run_id>/unpacked/`：
- `middle_json.json`（`docvortex.middle 2.0`）：块级 `type` / `index` / `level` / `bbox`（归一化）与块内段落文本。**没有行级断行或行级坐标**。
- `markdown.md`、`structured_content.json`：留档参考，不作为排版输入。

### 3.2 完整原生行级数据
`tools/extract_full_ocr.py` 用 MinerU **同一套本地 ONNX** 渲染 200 DPI 页面并抽行级几何：
- ch 主通道：`PPOCRv6ONNX(ch_PP-OCRv6_tiny_det_infer.onnx, ch_PP-OCRv6_small_rec_infer.onnx, ch_PP-OCRv6_small_rec_inference.yml, device="cpu")`
- seal 通道：`PPOCRv6ONNX(seal_PP-OCRv4_det_infer.onnx, ch_PP-OCRv6_small_rec_infer.onnx, ..., lang="seal")`
- `res = ocr(np.asarray(pil)); lines = res[0] or []`（兼容封面嵌套返回）
- 对齐：行中心落入 middle_json 块框优先，再按 IoU ≥ 0.08 回退，写入 `block_type` / `block_index` / `block_level` / `block_iou`；ch + seal 按 `(y0, x0)` 排序。

输出 `exp_full_zhaiyi1975_4/full_ocr.json`，schema `mineru-ocr-full-raw-v1`：
- 顶层：`pdf`（相对源库路径）、`sha256`、`dpi`、`model_tier`、`models`、`pages`
- 每页：`page`、`page_idx`、`width`、`height`、`scan`、`render_sec`、`ch_ocr_sec`、`seal_ocr_sec`、`line_count`、`char_count`、`lines`、`blocks`
- 每行：`channel`（`ch`/`seal`）、`quad`（4 点扫描坐标）、`bbox`、`text`、`conf`、`block_type`、`block_index`、`block_level`、`block_iou`

**没有 `full_ocr.json` 就无法做 1:1 还原**；middle_json 单独不够。

## 4. 现行还原规则 v1.0（实现于 `tools/restore_from_full.py`）

总原则：**全书一次标定，一次产出唯一 `RULE`；所有页共用；扫描坐标只进分类和溯源，不进排版 CSS。**

### 4.1 一次标定 `calibrate()`
- `SCALE = 0.72`（视图缩放系数，唯一经验值）
- 正文样本：`block_type == "text"`、`len(text) >= 18`、`bbox宽 > 0.5*页宽`、`0.05*页高 < y0 < 0.9*页高`，取中位统计
- `char_w_px = median(行宽/字数) * SCALE`
- `frame_width_px = (median(x1) - median(顶格基线 base_x)) * SCALE`
- `font_px = frame_width_px / median(正文行字数)`（由内容框宽 ÷ 每行中位字数反推，**不手填字号**）
- `line_height_px = median(相邻正文行中心距) * SCALE`
- **水平版心**：`frame_left_px = frame_right_px = (paper_width_px - frame_width_px)/2`。不从扫描 x0/x1 推左右边距（扫描仪裁切/放置偏移不是原书版心；本册右留白多 41px）。
- **垂直版心**：`frame_top_px = median(无页首标题页正文首行 y0) * SCALE`；`frame_bottom_px = paper_height_px - median(页码底 y1) * SCALE`；标题字号比、标题上/下间距取原生标题与正文首行中位差。
- `indent_px = 2 * font_px`；`para_gap_px = 0`（原书段间不加空距，靠段首缩进区分）；`pageno_bottom_px = 0`（页码钉在内容框底）
- **注记块规则**：原生块首行相对本页顶格基线偏移 > 3 正文单字宽者，取缩进 em 数与字号比的中位，作为全书唯一注记规则值（本册 8em / 0.877×正文）。

### 4.2 行分类 `line_classes()`
- `doc_title` / `paragraph_title` → `title` + `lv{level}`（居中，字号/上下间距取标定值）
- `page_number` → `pageno`（绝对定位，脱离正文流）
- `block_type is None` → `unlabeled`（边缘扫描噪点，脱流，仅在原扫描对应百分比位置留极淡锚点供点击溯源；**原始数据不删**）
- 注记块：块首行相对顶格基线偏移 > 3 字宽 → 整块 `note`（统一缩进线、自然收尾不拉满、字号按标定比）
- 正文段首：`middle_json` 原生块首行 **且** 相对本页顶格基线偏移在 `[1.2, 3.0]` 字宽内（约 2em）→ `para-start`，缩进统一取 2em。借此排除跨页续段（页首第一行接上页则不缩进），但**绝不把扫描 x0 当排版位置**。
- 段末 = 该原生块最后一条正文行（`fill=False`）；其余正文行 `justify`（`fill=True`）。

### 4.3 逐字字符格 `cell_widths()`
- 汉字固定 1em，逐字 `<span style="width:{w}em;flex:0 0 {w}em">`，`display:flex; align-items:baseline`。
- 标点（`unicodedata.category` 以 `P` 开头）可在 0.5–1em 内压缩：字数比内容框字格多出的行，先从标点占格扣减（最多 0.5×标点数），仍不足再整体按比例压回框内。
- 满行（含段首缩进行、段末恰好排满行）`fill=True` 严格等于内容框宽；段末短行 `fill=False` 只压缩超框部分、不强行拉长。
- **不改字数与断行**；字距恒定，不用 `text-align-last: justify` 或 `flex space-between`。

### 4.4 页码与字体
- `normalize_page_no()`：抽数字，统一 `·NN·`（OCR 常把装饰中点读成逗号或漏掉）；数字 1:1 保留，位置全书统一右下固定位。
- **主线字体**：`SimSun 700`（中易粗宋，用户按原书 p3 2× 扫描字形同尺度比对选定；`Noto Serif SC 600` 因细线感/尖锐衬线淘汰）。
- **HTML 实时字体切换机制**（`FONT_PRESETS` + `FONT_JS`）：仅改 `--ff / --fw / --stroke` 三个 CSS 变量，`.paper` / `.line.title` / `.line.pageno` 同步跟随；字号/行距/版心/字符格/断行/溯源全不动。7 档预设与 `font_candidates.html` 编号对齐，默认 SimSun 700；可覆盖字重（400/600/700/900）与描边（0/0.15/0.3/0.5px）；「载入本地字体」用 `FontFace` + blob URL 临时注入（仅本次会话，`.ttc` 多不支持）；`localStorage` 记住选择；`?p=3&font=fandolbold` URL 直达。
- **开源墨色备选**：`notes/_fonts/FandolSong-Bold.otf`（GPL + 字体例外，真粗书宋，可随成品打包）。尚未正式替换主线，用户仍在试效果。

## 5. 验收方法与实测基线

验收脚本：`restore_from_full.py` 生成 `notes/full_restore_compare.html` 与 `analysis/full_restore_check.json`。

**硬指标（样册 10 页）**
- `TOTAL_LINES = 264`，`TOTAL_CHARS = 6399`，`MISMATCH = 0`（每页 `ocr_lines == restored_lines + edge_noise`，`ocr_chars == restored_chars`）
- 正文 247 行右边缘 DOM max **1.89px**，超 2px 行 **0**
- 垂直偏差（还原行 vs 原扫描对应行）中位 **5.5px 扫描坐标**（≈0.12 行）、p90 **25.5px**；p1 中位 -128.5px（章首页标题前留白更大，按「全书规则统一」未逐页特判，如实记录）
- 边缘噪声：1 条（p2 左边缘 `"5"`），脱流仅留锚点

**当前 RULE 数值（仅本册，不可写死到全库）**
```
font_px=20.69  line_height_px=32.4  frame_width_px=558.72
paper_width_px=784.08  paper_height_px=1152.0
frame_left_px=frame_right_px=112.68  frame_top_px=165.6  frame_bottom_px=76.68
indent_px=41.38  para_gap_px=0.0  title_font_px=23.81
title_gap_top_px=44.64  title_gap_bottom_px=37.44
pageno_bottom_px=0.0  note_indent_em=8.0  note_font_px=18.15  col_count=1
font_family='SimSun, "宋体", serif'  font_weight=700
```

**PDF 视觉验证（非主线，仅用于确认固定物理尺寸与字形墨色）**
- `tools/make_pdf.py` 复用同一 `RULE` + `render_page()`，px 等比换 mm，Edge `--print-to-pdf` 输出 130×191mm（32 开比例），正文 9.724pt / 行距 15.227pt / 内容框 92.64mm；阅读器缩放只改显示倍率、不重排。
- `full_restore_v10.pdf`（SimSun 合成粗体）：字色纯黑 `#000`，但深黑像素 3642 vs 原扫描 33651，9.724pt 下墨量偏灰。
- `full_restore_v10_fandol.pdf`（FandolSong Bold）：Type3 矢量自包含、文字层单份可检索，深黑像素 18836，视觉接近原书；文字层核心字符 5946=5946、0 mismatch。对照图 `notes/full_restore_pdf_compare.png`。

## 6. 实际工作 SOP（新册次）

1. **确认输入**：源 PDF 只读路径；先查页数、是否纯扫描、有无文字层；记录 SHA256。
2. **全功能扫描**：复制 `config/exp_g.json` 改 `runs[0].id` / `rel`，执行 `run_exp.py <config.json>`；确认 `zip_ok=true`、`unpacked/middle_json.json` 存在；若 `cleanup_blocked=true` 但 zip 有效，属已知 safe-delete 退出码干扰，以 zip 为准。
3. **抽完整原生行级数据**：把 `extract_full_ocr.py` 的 `PDF_REL` / `RUN_ID` / `OUT` / 扫描文件名前缀指向新册并运行；核对 `line_count` / `char_count` 与页面观感，禁止手工改字。
4. **一次标定还原**：运行 `restore_from_full.py`（先适配 `FULL` 路径与输出命名）；检查 `MISMATCH=0`、右边缘误差、垂直偏差、原生块归属率、页码规范化结果。
5. **人工抽检**：逐页对照原扫描，重点看段首缩进是否误判、出处/落款块是否拆错、边缘噪声是否脱流、标题层级与页码位置。发现偏差先判断是**规则缺项**还是**该册特例**，不得逐页打补丁。
6. **记录与修订**：把新册 RULE、偏差与结论追加到本文件 §5 或新增「实际工作记录」小节；若规则需升级，升版本号并写明适用范围与回退条件。

**跨册推广边界**：块偏移 + 原生块边界信号不依赖具体文字，同类横排单栏刊物可自动命中；但居中/右对齐落款、落款与正文未拆块、多栏版式、只有单处注记时，必须按该册样本重新标定并人工抽检后才启用，**不得把本册 8em / 0.877 / 20.69px 等常量写死到全库**。

## 7. 已否决 / 已撤回清单（防止重犯）

| # | 错误路线 | 否决原因 |
|---|---|---|
| 1 | 为「无 AI」砍 MinerU 自带 VLM / Layout / seal / Table / MFR | 这些是扫描阶段本身能力，用户严厉纠偏 |
| 2 | 用扫描块坐标绝对定位，复刻歪斜、裁切偏移、字号漂移 | 扫描坐标是拍摄缺陷，不是原书版式标准 |
| 3 | 把 OCR 后副产品当「事前预分类」、主观标签算 P/R、把正确印章/头像称误报 | 概念错误，全部撤回 |
| 4 | 页级坐标 1:1 复刻冒充「重制」、四层溯源证据链 / 双向索引 / manifest 工程 | 与目标偏移；用户只要轻量「点击行高亮原图 quad」 |
| 5 | 只用 `raw_ocr.json`（纯 det+rec 15 页）做全量还原 | 口径过窄，无 middle_json 原生块标签与 seal 通道 |
| 6 | `text-align-last: justify` / `flex space-between` 两端对齐 | 预览不生效或拉扯字距；改为逐字固定字符格 + 标点压缩 |
| 7 | 段末行不压缩 / 全行平均拉伸 | 造成 26/28 字行对 27 字内容框多一字或少一字 |
| 8 | `Noto Serif SC 600` 正文 | 横画细如线、衬线尖锐，用户否定 |
| 9 | CSS `-webkit-text-stroke` / PDF `2 Tr` 补墨 | 前者使 PDF 文字层逐字重复（11872 vs 5946），后者被 PDFium 钳成黑块（71232） |
| 10 | 双层 PDF（原图叠隐藏文本层） | 视觉保真但未处理文字部分，不满足需求 |
| 11 | 左右边距不对称照搬扫描件 / 页码随扫描左右跳 | 扫描仪裁切偏移不是版心规则；页码应全书统一固定位 |
| 12 | 从扫描 x0 推断段首缩进 / 逐页自适应字号行距 | 违反「全书统一规则」；缩进量取规则 2em，行类判定才参考相对偏移 |
| 13 | 把边缘噪声 `"5"` 当正文行 / 把落款当顶格正文硬拆 | 未归属原生块脱流仅留锚点；>3em 大缩进原生块走注记规则 |

## 8. 文件索引

**现行（v1.0 依赖）**
- `README.md`、`docs/MILESTONE_V1_RULES.md`：本交接基线
- `tools/lab_common.py`、`tools/entry.py`、`tools/run_exp.py`：环境与 MinerU 调用
- `tools/extract_full_ocr.py`：完整原生行级数据抽取
- `tools/restore_from_full.py`：一次标定 + 确定性还原 + 对照页 + 字体切换
- `config/mineru.yaml`、`config/exp_g.json`：现行配置与样册任务
- `exp_full_zhaiyi1975_4/full_ocr.json`、`runs/G_zhaiyi1975_4_standard/unpacked/`：样册原生数据
- `notes/full_restore_compare.html`、`analysis/full_restore_check.json`：样张与验收
- `notes/_fonts/`：FandolSong Bold / Regular（开源备选）
- `tools/make_pdf.py`、`notes/full_restore_v10*.pdf`：仅视觉验证，非主线

**过程留档（不要当现行规则）**
- `docs/REQUIREMENTS.md`：历史需求定义与实验口径演进
- `docs/REPORT.md`、`NOISE_REPORT.md`、`ROUTE_REPORT.md`、`REMAKE_REPORT.md`：早期实验报告
- `tools/restore_deterministic.py`、`tools/ocr_raw_run.py`、`tools/noise_filter.py`、`tools/make_*_demo.py`、`make_clean_compare.py`、`make_pdf.py` 之外的历史可视化脚本
- `notes/restore_compare.html`、`clean_compare.html`、`noise_demo.html`、`remake_demo.html`、`page_cases.html`、`font_candidates.html`：历史样张与字体候选对照
- `config/exp_a.json`–`exp_f.json`、`analysis/*`、`logs/*`、`samples/*`：早期实验数据与日志
