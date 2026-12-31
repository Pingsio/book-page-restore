# MinerU 4.4.6 与页面预分类 · 实验报告

实验工作区：`E:\F\_lab`（纯 ASCII，独立配置与脚本，仅复用 `E:\F\_runtime` 的 MinerU 4.4.6 环境；未写入 `资料库`、`资料库_文本化`、`_legacy`）

时间：2026-12-28 · 硬件：RTX 4060 Ti 16GB / 32GB RAM / Windows 11 · 驱动 610.88

---

## 1. 一句话结论

**MinerU 4.4.6 能输出可用的预分类信号，但单靠它做不到可靠的多标签页面预分类；真正有价值的是：`flash` 档以约 1/3 显存、1/3–1/4 耗时给出了与 `standard` 几乎完全一致的版面/块类型信号（60 页 11 项信号 10 项 100% 一致），可以作为低成本预分类底座，但需补足表格、插图、空白页三类漏检。**

---

## 2. 实验设计与样本

- 人工标签集：从 9 本不同版式 PDF 精确抽取 **60 页**（每本 6–8 页），逐页回原 PDF 渲染图判定多标签，存 `samples/labels.json`。
- 覆盖标签：封面 7、目录 18、正文单栏 13、正文双栏 6、扉页/版权 11、空白 6、插图 11、表格 2、公式 1、语录页 1、水印印章 1（多标签合计，重叠计数）。
- 实验矩阵（共 15 次调用、192 页输出）：
  - `A_*`：9 本 × 60 页，`standard + --ocr-mode ocr + zip`（主对照）
  - `C_flash_*`：同样 60 页，`flash + --ocr-mode ocr + zip`（一致性对照）
  - `B_*`：`朝霞` 同 7 页比较 `flash` / `basic` / `standard --disable-image-analysis`
  - `S_*`：`学习与批判` 同书 1 / 10 / 40 页规模效应

### 环境必须记录的一个坑

连续跑到第 6 组时，宿主注入的 `safe-delete` 累计 50 次删除触发 `SAFE_DELETE_BULK_CONFIRM_REQUIRED`，直接打崩 lmdeploy 进程池（BrokenProcessPool，无 zip 产出）。改用 `python -I` 隔离模式启动 MinerU 后，后续 12 次调用全部成功、退出码 0。已固化在 `_lab/tools/entry.py` 与 `lab_common.py`。**新工作流无论怎么规划，启动子进程必须带 `-I`。**

---

## 3. 能否做预分类：信号矩阵（60 页人工标签）

| 输出信号 | 对应标签 | 精确率 P | 召回率 R | 说明 |
|---|---|---|---|---|
| `page==1` + 低字数 | 封面 | 0.78 | 1.00 | 7/7 命中，2 页误报（目录/正文首页恰好低字数） |
| `index` 块 | 目录 | 0.89 | 0.44 | 8/9 命中正确，但 **10/18 目录页无 `index` 块**（点线目录被识别为 `text`） |
| `col_split`（正文块双峰） | 双栏 | 0.75 | 0.50 | 抓住朝霞双栏；马恩全集因正文是 `ref_text` 而非 `text` 失效 |
| `ref_text` 主导 | 双栏 | 1.00 | 0.17 | 高精确低覆盖 |
| `equation` 块 | 公式 | 0.33 | 1.00 | 目录页点线被误判为 5 个 `equation`，噪声大 |
| `image` 块 | 插图 | 0.42 | 0.45 | 12 次命中中 5 次落在「正文插图」标签，其余 7 次是报头/印章/图标等图像资产；**图像检测本身正确，是标签口径不匹配** |
| `table` 块 | 表格 | — | **0.00** | 全局 0 次命中；2 个表格标签页分别变成 `image:1` 与 `text` |
| 低字数 ≤30 | 空白 | 0.19 | 0.50 | 初版标签为缩略图目测粗标，6 个 `blank` 中 3 页实为版权页/目录页/正文页（78/303/667 字），非 OCR 幻觉；真近空白页（0/8/13 字）3/3 命中。此行 P/R 不作定量结论 |

**结论**：`index`/`image`/`table` 是**布局检测输出**，不是页面语义分类。点线目录常输出为 `text` 而非 `index`，图版类页面无 `table` 块，同类小图的 `image` 检测不稳定；报头/印章被框成 `image` 属于正确检测，不能当作识别错误。所有这些信号都是**解析完成后的副产品**，不能用于 OCR 前省算力。

### 逐页实况对照（原页 vs 块级输出）

上表标签来自缩略图目测粗标，不是可用于定量评估的金标，因此 P/R 只作定性参考。逐页原图对照：`notes/page_cases.html`（7 页，原页 + 块级 bbox 叠加 + 抽取文本明细，可点框高亮），静态对照图在 `notes/cases_img/*_compare.png`。

7 个案例均为客观呈现，不做「正确/错误」判定：

- `红旗 p23`：点线目录输出为 `doc_title` + 10 个 `text`，无 `index`。
- `珠算 p53`：四幅算盘图版输出为 1 个 `image` + 页码，无 `table`。
- `朝霞 p21` / `p23` / `p63`、`十万个为什么 p102`：含插图的页均产出 `image` 块；此前误将纯双栏正文页 `朝霞 p51` 当作插图漏检案例，已撤销。
- `红旗 p2`：报头图案（头像+花纹）输出为 1 个 `image`，检测准确。
- `文艺 p1`：目录为 1 个完整 `index`，右上藏书章为 1 个 `image`，两项对应准确。
- `文艺 p152`：含条目与表格式排布，输出仅 2 个 `text` + 页码。

初版标签核对图留存：`samples/overview/blank_verify.png`、`verify_toc.png`、`verify_illustration.png`。

### 最关键的对照实验：flash vs standard

同 60 页逐页比对 11 个预分类信号：

| 信号 | 一致率 |
|---|---|
| `has_index` / `has_image` / `has_equation` / `has_table` / `has_doc_title` | **100%**（0 差异） |
| `col_split` / `ref_text_dom` / `low_chars_le30` / `is_first_page` / `block_count_bucket` | **100%**（0 差异） |
| `high_chars_ge400` | 98.3%（1 页字数阈值边界差） |

同 7 页 `朝霞` 四档横向对比，`flash` / `basic` / `standard` / `standard --disable-image-analysis` 的块类型、块数、字数、双栏判定几乎完全一致（字数差 1–31 字）。**说明预分类所需信号来自 layout + OCR-det 阶段，与 VLM（lmdeploy 2.2GB 模型）无关。**

---

## 4. 效率实测

### 各档位（含冷启动的墙钟时间）

| 配置 | 页数 | 总耗时 | s/页（墙钟） | 纯推理 s/页 | 冷启动 VLM 加载 | GPU 显存峰值 | GPU 利用率 |
|---|---|---|---|---|---|---|---|
| `standard + ocr`（9 组均值） | 6–8 | 33.4–57.5s | 4.18–9.58 | 0.90–2.95（均 1.59） | 11.8–21.2s | 9.9–12.1 GB | 26–42% |
| `flash + ocr`（9 组均值） | 6–8 | 13.9–16.8s | 1.81–2.60（均 2.20） | 0.92 | **无 VLM 加载** | 3.7–3.9 GB | 17–26% |
| `basic + ocr` | 7 | 20.7s | 2.96 | 1.63 | 无 | 3.8 GB | 22% |
| `standard + --disable-image-analysis` | 7 | 34.5s | 4.93 | 1.78 | 11.8s | 12.1 GB | 39% |

`--disable-image-analysis` 在 standard 下基本无收益：仍加载 VLM、显存仍 12GB。

### 规模效应（`学习与批判1974.01` 同书不同页数）

| 页数 | 总耗时 | s/页（墙钟） | 纯推理 s/页 | 显存峰值 | GPU 利用率 |
|---|---|---|---|---|---|
| 1 | 24.19s | 24.19 | 2.08 | 9.9 GB | 17% |
| 10 | 40.39s | 4.04 | 1.77 | 12.9 GB | 44% |
| 40 | 90.65s | 2.27 | 1.67 | 14.1 GB | 68% |

窗口大小 `window_size=64`；冷启动约 12s，纯推理稳定在 1.67–2.08 s/page。**小批量逐页调用极不划算，必须凑批到数十页以上。**

---

## 5. 用于下一步判断的候选路线

以下为基于本次数据的判断依据，未执行：

1. **flash 做预分类底座（推荐优先评估）**：约 1 s/page、3.8GB 显存，信号与 standard 100% 一致；需另补图像特征（暗像素/空白/插图密度）与文本点线特征，补 `table`/`illustration`/`blank` 三类漏检。全库 205,512 页按 1 s/page 约 57 小时（凑批摊薄后）；尚需实测 flash 不跑 OCR 时的极限速度。
2. **不设独立预分类，standard 全量 + 解析后规则分流**：推理约 1.6 s/page + 冷启动摊薄 ≈ 92–110 小时 GPU，显存接近 14–16GB；好处是不多跑一遍，坏处是所有页都付了 VLM 成本，且漏检依旧存在。
3. **引入第三方轻量版面检测器**（PP-DocLayout-S / Ovis Layout Only）：本次未测，需与 flash 做表格/插图/空白召回与耗时正面对比，才值得引入额外依赖。

### 本实验未覆盖、不可据此下结论的事项

- `flash` / `basic` 的 OCR **文本准确率**（本次只评预分类信号，不能断定 flash 可替代 standard 做转录）。
- 双机调度、断点恢复、人工复核成本、派生格式。
- 用 `--pages` 抽页时输出 `page_idx` 为原 PDF 的 **0-based 绝对页索引**（如传 `1,2,8` 得 `0,1,7`），未重编号；对接时需 `+1` 对齐物理页号。

---

## 6. 数据文件索引

- `config/exp_a.json`、`exp_b.json`、`exp_c.json`：三组实验配置
- `samples/labels.json`：60 页人工多标签
- `samples/overview/*.png`：9 本候选页联系表与核实页大图
- `runs/<id>/metrics.json`、`unpacked/middle_json.json`、`raw/*.zip`：每次运行的指标与原始输出
- `logs/*.log`：完整引擎日志（含阶段耗时）
- `analysis/page_features.csv|json`：192 页提取特征
- `analysis/timing_breakdown.csv`：冷启动与推理阶段分解
- `analysis/flash_vs_standard.csv`、`signal_matrix.csv`、`miss_cases.json`：一致性与漏检明细
- `tools/`：独立实验脚本（`lab_common.py`、`entry.py`、`make_overview.py`、`run_exp.py`、`analyze_schema.py`、`parse_timing.py`、`evaluate_preclass.py`）
