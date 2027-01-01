# 书籍数字化 · 实际工作初版规则 v1.0（里程碑交接入口）

> 生效日期：2026-12-29。实验阶段结项，本文件及 `docs/MILESTONE_V1_RULES.md` 为**现行规则基线**。
> 另一个 AI / 新会话：只读这两份文件即可直接继承工作区，不需要额外口头说明。后续实际册次的校验结果回写 `MILESTONE_V1_RULES.md`。

## 1. 一句话目标

以 MinerU 全功能扫描的**完整原生数据**为唯一输入，用**确定性程序规则**做**页级 1:1 原书还原**：一页原图对应一页处理页，行数/每行字数/内容顺序与原页一致，全书统一一套版式规则，点击还原行可高亮原扫描字框溯源。扫描之后**零新增 AI 模型、零纠错、零剔噪、零逐页自适应、零跨页合并**。

## 2. 环境与硬约束（违反会直接失败或污染）

| 路径 | 用途 | 规则 |
|---|---|---|
| `E:/F/资料库` | 源 PDF 库 | **只读**，绝不写回 |
| `E:/F/_runtime` | Python 虚拟环境、模型、缓存 | 纯 ASCII 路径；`mineru-venv/Scripts/python.exe` |
| `E:/F/_lab` | 唯一工作区 | 本目录内读写 |
| `C:/Users/Administrator/WorkBuddy/...` | 对话记录 | **禁止**在 C 盘建工程文件 |
| `_legacy` | 旧工作区规则 | 冻结，**不继承**；任务书、旧 `资料库_文本化` 规则仅供参考 |

- 所有子进程统一 `python -I`（隔离模式），绕开宿主注入的 `sitecustomize`；否则 safe-delete 累计阈值会打断 lmdeploy 进程池。
- MinerU 配置：`MINERU_CONFIG=E:/F/_lab/config/mineru.yaml`，`TMP/TEMP=E:/F/_runtime/tmp`，由 `tools/lab_common.py:setup_env()` 统一设置。
- 所有 `_lab` 产出在实验期标注为实验阶段；自本里程碑起按 v1.0 规则进入实际工作初版，继续在实际册次校验。

## 3. 现行主链路（三步，不要绕开）

```bash
# ① MinerU 全功能扫描（standard，Layout/VLM/OCR/Table/MFR/seal 全开，禁止降级）
"E:/F/_runtime/mineru-venv/Scripts/python.exe" -I "E:/F/_lab/tools/run_exp.py" "E:/F/_lab/config/exp_g.json"

# ② 抽取完整原生行级数据（middle_json 原生块标签 + 同套 PP-OCRv6 ch / PP-OCRv4 seal 行级 quad）
"E:/F/_runtime/mineru-venv/Scripts/python.exe" -I "E:/F/_lab/tools/extract_full_ocr.py"

# ③ 一次标定 + 确定性还原，生成对照页与验收 JSON
"E:/F/_runtime/mineru-venv/Scripts/python.exe" -I "E:/F/_lab/tools/restore_from_full.py"
```

产物：
- `runs/<run_id>/unpacked/{middle_json.json, markdown.md, structured_content.json}`
- `exp_full_zhaiyi1975_4/full_ocr.json`（schema `mineru-ocr-full-raw-v1`）
- `notes/full_restore_compare.html`（原扫描 vs 还原，页码切换、行点击溯源、**实时字体切换**）
- `analysis/full_restore_check.json`（RULE + 逐页验收指标）

新册次：复制/改写 `config/exp_g.json` 的 `runs[0].rel` 与 `id`，并把 `extract_full_ocr.py` 顶部的 `PDF_REL` / `RUN_ID` / `OUT` 指向新册；详见 `MILESTONE_V1_RULES.md` §7 实际工作 SOP。

## 4. 现行规则要点（详见 MILESTONE_V1_RULES.md §4）

- **模型边界**：`--tier standard --ocr-mode ocr --format zip`，`disable_image_analysis=false`。MinerU 自带 Layout / VLM / OCR det+rec / seal / Table / MFR 全部是扫描阶段本身，**一个不砍**。「无 AI 模型处理」只约束扫描之后不再叠加新模型。
- **数据契约**：`middle_json` 只有块级 bbox 与段落文本，无行级断行；行级 quad/文本/置信度来自同套本地 PP-OCRv6 ch + PP-OCRv4 seal，按行中心落入块框 + IoU 回退对齐原生块。两者合并才是「完整原生数据」。
- **扫描坐标用途**：只用于跨源对齐、行类判定与溯源锚点，**绝不作为排版位置**。
- **版式规则**：全书一次标定（中位统计，无逐页自适应）；内容框水平居中、左右留白对称；垂直版心由天头/地脚/标题间距标定；正文逐字固定字符格 + 标点 0.5–1em 压缩保证右边缘齐整；段首缩进统一 2em，段首由「原生块首行 + 相对顶格基线约 2 字偏移」判定；页码统一 `·NN·` 并绝对定位钉在框底；未归属原生块的边缘噪声脱流、仅留淡锚点；出处/落款块按一次标定的缩进/字号比统一处理。
- **字体**：主线 `SimSun 700`（用户按原书 2× 字形比对选定）。HTML 已内建 7 档预设 + 字重/描边覆盖 + 临时载入本地字体 + `?font=fandolbold&p=3` URL 直达；只改字形，不动版式。开源真粗书宋 `FandolSong Bold` 为墨色备选，尚未正式替换主线。

## 5. 已验证基线 A（残缺样册：《摘译 外国哲学历史经济 1975 第 4 期》，仅原刊第 84–93 页 / 10 页）

- 264 行 / 6399 字，**0 mismatch**；正文 247 行右边缘 DOM max **1.89px**、超 2px 行 **0**。
- 垂直偏差中位 **5.5px 扫描坐标**（≈0.12 行）、p90 25.5px；p1 中位 -128.5px（章首页标题前留白更大，按「全书规则统一」未逐页特判，已如实记录）。
- 标定 RULE：`font_px=20.69`、`line_height_px=32.4`、`frame_width_px=558.72`、`frame_left/right=112.68`、`frame_top=165.6`、`frame_bottom=76.68`、`indent_px=41.38`、`title_font_px=23.81`、`title_gap_top/bottom=44.64/37.44`、`note_indent_em=8.0`、`note_font_px=18.15`。
- 固定物理尺寸 PDF（仅视觉验证用，非主线）：`notes/full_restore_v10.pdf`（SimSun 合成粗体，字色纯黑但墨量偏灰）、`notes/full_restore_v10_fandol.pdf`（FandolSong Bold 真粗书宋，墨色接近原书）；文字层 5946=5946，130×191mm，正文 9.724pt / 行距 15.227pt。

## 5b. 现行完整册基线 B：《摘译 外国哲学历史经济 1975 第 1 期（总第一期）》168 页

- 数据现成：`exp_overnight/O_1975_1_8dd9a93f/full_ocr.json`（p167 `[General Information]` 确认为总第一期、页数 163、1975.01 上海人民出版社；p1 封面、p2–3 目录、p4–166 正文、p167 元数据、p168 封底附录目录）。与基线 A 同刊同版式：每行中位 27 字、行距/页高 0.02815、天头/页高 0.1417（A 为 0.028125 / 0.1437）。
- 新工作台：`tools/restore_full_book.py` → `notes/full_book_compare.html`（168 页双版对照、页索引抽屉/进度滑块、并排/仅原件/仅还原视图、自适应缩放、原件 1600px 高清放大弹窗、**12 套书刊/阅读字体切换 + 字体总览并排预览**、噪声锚点显示开关、点击行/表格/锚点高亮原图 quad、复制本页 1:1 文本）+ `analysis/full_book_check.json`；`--html-only` 可跳过图片重生成。缩略图与高清图目录 `notes/full_book_img`、`notes/full_book_hi` 均按 `W*SCALE × H*SCALE` 等比生成（修复 2026-12-30 发现的纵向拉伸）。
- 字体内嵌于 `notes/_fonts/`（WOFF2，OFL 1.1 / 系统字体授权）：FandolSong Bold/Reg、霞鹜新致宋、霞鹜文楷 GB Medium、思源宋体 Noto Serif SC 可变 100–900；外加 Windows 系统字体 SimSun 400/700、KaiTi、FangSong、PMingLiU。修复 `--ff/--fw/--stroke` 定义在 `body` 上覆盖 `<html>` 内联值导致切换无效的问题。
- 守恒：168 页 / 4,994 行 / 101,400 字，**0 mismatch**；正文流 4,000 行、表格行 136（7 个原生 Table 块 HTML）、页码 158（6 页按页序推算并标 `?`）、seal/未归属锚点 700 条（脱流保留）。
- **逆向标定原书规则（2026-12-30 v3，取代 v2 的压缩行距补丁）**：`tools/inverse_layout.py` 从 156 个正文页的扫描几何一次性推断原书生成参数，输出 `analysis/inverse_layout.json`（含每参数分位数与样本量）；`restore_full_book.py` 只按这套规则正向生成，不再逐页压缩或跟随扫描偏移。
  - 版心：长行宽度 75 分位 `2579` 扫描 px → `frame_width_px=562.44`，水平居中（`left/right=111.61`），不跟随各页扫描左右漂移。
  - 正文两档由页级满行字格宽无先验 2-means 聚类得到：`normal` 27 字/行、`cw=95.15` 扫描 px、`font=20.83px`、`line_height=32.48px`（153 页）；`dense` 32 字/行、`cw=80.69`、`font=17.58px`、`line_height=29.46px`（9 页）。行距取同块相邻行中心距 25 分位（真实 baseline 间距，排除跨块大间距），不再为防溢出把全书压到 25.98px。
  - 小字档 `font=17.04px`（33 字/行）；脚注行距 `26.68px`、出处/落款行距由各自原生块单独标定。小字按块级语义+相对几何统一判定，整块同档。
  - 天头 `164.59px`、页码顶 `1050.76px`、安全内容高 `886.17px`；标题 `font=27.69px`、`gap_bottom=40.98px`、顶部零额外下推；段首缩进 `2em`；目录行距由 index 行 y 差标定，同排左右碎片合并。
  - 脚注区改为 flex `margin-top:auto` 贴版心底，从结构上消除正文/脚注重叠；页码按原生行投票为**奇数 PDF 页左、偶数 PDF 页右**。
- **正向占位校验与 OCR 异常反查**：`analysis/inverse_layout.json` 按统一规则预测每页末端并给出填充率、距页码余量与诊断；`tools/dom_audit.py` 用 Chrome headless 实测全册几何写入 `analysis/dom_layout_audit.json`。DOM 实测：**越纸 0、压页码 0、脚注压页码 0、正文撞脚注 0**；正文页填充分位 `0.432 / 0.774 / 0.885 / 0.957 / 0.990`（满页 99%，与原生行距 27×32.48=877px / 可用 886.17px 精确吻合；改前统一压缩行距仅占 4/5）。7 个稀疏/紧贴异常页（p24/36/44/59/71/88/166）逐页核对原扫描，全部为密排满页、插图页、表格页或文章/编后结束页，无 OCR 漏行；目录 OCR 把「目」读成「日」按 1:1 保留未纠错；seal 通道 671 条碎片脱流为溯源锚点。
- 守恒不变：168 页 / 4,994 行 / 101,400 字、**0 mismatch**；工作台显示本页档位/行距/填充率，异常页在页索引中标红框。
- **v4 全册标题层级与页码规则（2026-12-30 晚，取代 v3 的标题与页码实现）**：从全册 20 个文章起始页与 47 条文中标题统计逆向，消除此前「大标题页居中、第 7 页小一号、p13 小标题放大且贴住上文」三类问题的共同根因，不逐页打补丁：
  - 页码识别改为**原生标签 + 页码带（y>0.90H）+ 纯页码格式 + 左右外侧位置**三通道；修复 p7「4」被 MinerU 误标 `text` 导致整页降级为 `back-matter`、按 0.818 倍字号渲染的问题；无页码行不再判为正文页（p168 电子书目录清单归入 back-matter）。页码 DOM 直接挂 `.paper`，`top=pageno_top_px=1050.76px` 全书统一，不再随大标题页版心下沉漂移。
  - 一级标题（`main`，20 页实测 `title_top=256.15px`、`title_sink=91.56px`、`title_font=28.78px`、`title_gap_bottom=38.59px`）：文章起始页版心顶从 `frame_top=164.59px` 统一下沉至 `256.15px`，正文随后贴底排至页码上方；块内多行标题只在末行后加一次 `title_gap_bottom`（修复 p30/p100 两行标题溢出）。同排碎片（如 p89「柏 露」、p165「编 后」）按 `by_row` 合并为一个视觉行。
  - 文中标题层级由几何+排版惯例全书统一判定：`section`（独立小节，占正文同号 `20.83px` + 加粗居中，上下各空 `paragraph_title_blank_px=31.94px`，短标题按 `min_width_em=6.92` 拉开字距，修复 p13「火上加油」）；`compact`（`附录`/数字编号条目，同号加粗、上下不空行）；`subtitle`（大标题区内的短署名行，随标题区排流不额外留白）。
  - 验收：DOM 全册 **越纸 0、压页码 0、脚注压页码 0、正文撞脚注 0**；正向占位 `overflow_pages=[]`，正文填充分位 `0.465 / 0.948 / 0.988 / 0.990 / 0.990`；守恒 4,994 行 / 101,400 字 **0 mismatch**。异常反查清单收敛为 9 页（p24/36/44/59/71/78/88/165/166），均为密排满页、插图/表格页或自然结束页。视觉逐行核对 p4/p7/p13 与原扫描对齐。
- **v5 块级 ↔ 行级数据归一层（2026-12-30 晚，消除“页码行漏检 → 整页降级”这一整类故障）**：`inverse_layout.reconcile_block_lines()` 在标定与渲染前做一次确定性的双层归一——行级是 PP-OCR 检测结果、可能漏检孤立小字；MinerU `middle_json` 原生块是全量结构真值。对文本类块白名单中「行级零命中且块文本非空」的块补一条 `origin="block"` 溯源行（矩形 quad = 块框、`conf=None`，点击可高亮回原件），排除 image/table/footer/equation/code 等有专门建模路径的块；幂等，不改原始 `full_ocr.json`。补行信息进入 `rule.evidence.block_reconciled`、`stat.block_reconciled`、工作台页指标 chip 与 `totals`，作为 OCR 级反查线索显式可见。
  - 根因：p6/8/10/11/12/80 页码（3/5/7/8/9/77）被 PP-OCR 漏检，但 MinerU 原生 `page_number` 块完整存在；v4 仅看 `lines` 判页类，6 页被误判 `back-matter` 走 `bm-line` 小字 1.4 倍行高兜底（无字符格、无两端对齐、无页码），用户看到“行距很小、比原页更挤、没有页码”；p25 顶部公式噪声块一并补入但归锚点，不污染正文。
  - 验收：正文页 156 → **163**，补行 7 条；6/8/10/11/12/80 恢复常规档 `20.83px / 32.48px`，页码 `·3·/·5·/·7·/·8·/·9·/·77·` 与奇偶侧一致；全册 168 页 / 5,001 行 / 101,427 字 **0 mismatch**；DOM **越纸 0、压页码 0、脚注压页码 0、正文撞脚注 0**；异常反查清单仍为 9 页。视觉逐行核对 p6/p8/p10/p11/p25 与原扫描对齐。
- **工作台 v6 全册多页缩略图总览（2026-12-30 夜，`G` 键 /「全册缩略图」按钮）**：168 页逐页双版等比例并排缩略，用于一眼核对全册节奏（大标题下沉、页码奇偶、行距/填充突变、成片异常），并按类筛选直达单页。原扫描侧复用 `full_book_img/*.jpg` 懒加载；还原侧按视口 IntersectionObserver 按需克隆真实 `.paper` DOM 并 `transform:scale()` 缩放，切字体自动重建，零额外图片文件、零新增模型。筛选：全部 / 异常反查 9 / 正文大标题 22 / 文中标题 36 / 密排 9 / 表格 7 / 脚注 / 块补行 7 / 非正文 5；尺寸小中大三档；「定位当前页」、Esc 关闭、点击卡片直达。Chrome headless 实测 168 卡片、0 JS 报错、各筛选与跳转行为正确。
- **工作台 v8 字形倍率参数（2026-12-31 17:45，`--gs`）**：`rule.glyph_scale`（标定初值 **0.97**，见 v9 更新为 **0.927**）与工具栏滑块（90%–102%）——只缩放字形 `font-size`（正文 cells / 文中标题 / 标题 / 署名 / 小字 / 脚注 / 页码），**字格步进改为以基准字号定死的 px**、行高 px 固定，故字母位置、换行、对齐、版心、行距、填充、页码顶全部不动。依据：实测原书印刷字墨迹高中位 19.4px（24 条满行样本，字格 20.75px，比值 0.933），默认字体 LXGWNeoZhiSong @900 在 20.83px 下墨迹高 20px、宽 21px（0.960 / 超格 0.17px），故取 19.4/20 ≈ 0.97 让字形高与书页接近，肉眼更松。改动：`inverse_layout.py` 增 `glyph_scale`；`restore_full_book.py` 的 `emit_cells` / 文中标题 span 宽由 `em` 改为 `px`（锁步进）、`emit_cells` 的 `padding-left` 由 `em` 改 `px`，所有按档位字号渲染的行内联改 `--lfs`、CSS 统一 `font-size:calc(var(--lfs,var(--fs)) * var(--gs))`；`.line.title` 字号乘 `--gs`、行高改固定 `calc(var(--tfs) * 1.25)`；`.line.byline` 行高固定为 `calc(1.4 * var(--lfs,var(--fs)))`；`.pageno` 字号 `calc(.72em * var(--gs))`；`:root --gs` 由规则注入，滑块调 `html` 的 `--gs` 实时生效（缩略图克隆同继承）。验收：Chrome 实测 gs=1.00 与 0.97 下 p10/p13/p24/p100 的 `.line` top/bottom、行高、字格宽（20.578px）、lastBottom 完全一致，仅 `font-size` 20.83→20.2051px；滑块 94% → 19.5802px 且 metrics 显示 `字形 ×0.940`；DOM 越纸/压页码/脚注压页码/正文撞脚注仍全 0，守恒 5,001 行 / 101,427 字 / 0 mismatch；异常反查仍 9 页；正向占位与填充分位不变。
- **工作台 v9 默认字形倍率定档 0.927（2026-12-31 18:00）**：用户逐页对照原扫描实测，92.70% 时字形大小最贴近原书，定为默认值。`inverse_layout.py` 的 `rule.glyph_scale` 0.97 → **0.927**；滑块步进 0.25% → **0.1%**（原 0.25% 网格上 92.70 不是合法刻度，浏览器会把滑块吸附到 92.75，且用户拖走后无法再选回 92.70；现 90 + 0.1k 精确命中 92.7，与 `--gs` 三位小数一一对应）。验收：重渲染后 HTML `:root --gs:0.927`、滑块 `value=92.70`、显示 `92.70%`；Chrome 实测正文 computed `font-size` = **19.3094px**（20.83×0.927）、密排 16.2967px、小字/脚注 15.7961px、大标题 26.6781px；滑块 95%→92.7% 往返后 `--gs` 回到 0.927 且字号复原；DOM 全册越纸/压页码/脚注压页码/正文撞脚注仍全 0，守恒 5,001 行 / 101,427 字 / 0 mismatch，异常反查仍 9 页，填充分位与行位不变。
- **目录页（TOC）专用还原 + 页码水平锚点修复（2026-12-31 晚）**：目录页不再与正文同构混排，而由同一份确定性解析结果驱动标定与渲染。
  - 解析（`inverse_layout.py` 新增 `toc_visual_rows / parse_toc / _toc_heavy_score`）：行级 `index` 碎片 → 纵向重叠聚视觉行 → 摘出浮动标签（≤4 字、无数字/点、贴版心左缘）与其盒装正文行（中心在 ±0.8 行距内；续行缩进 `wrap`）→ 其余行按离版心左缘 >2.2 字格分二级来源行、否则一级条目并按首个引导点串拆左题名/右尾块 → 组装 `units`（行与盒按 y 排序），相邻行中心距 ≥1.5 倍行距判组间空行。
  - 标定（`inverse_calibrate` 纳入 `cls=="toc"` 页）：`toc_line_height_px=34.34`（行距中位）、`toc_group_gap_px=33.46`（组间距中位 − 行距）、`toc_l1_font_px=23.7`、`toc_l2_font_px=19.78`、`toc_box_indent_px=135.16`、`toc_box_wrap_px=21.47`、`toc_source_indent_px=45.45`（扫描墨迹起点中位，8 样本）、`toc_heading_pitch_px=40.28`（「目　录」夹一全角空格的字格）；粗重黑体题名由扫描 9×9 腐蚀存活率 2-means 分离（lo 0.082 / hi 0.298，3 条：p2「病入膏肓，回天无术」、p3「昏惨惨似灯将尽」「编后」）；引导点几何由行带内孤立小墨迹块实测（662 对样本：点距 6.54px、点宽 3.05px、相对行中心高低 +1.42px）；证据全部写入 `rule.evidence`。
  - 渲染（`restore_full_book.py`）：一级条目＝题名（黑体题名用系统黑体 SimHei/YaHei/Noto Sans SC 回退 + 0.02em 描边）+ 引导点 + 右对齐尾块（作者/页码按二级字号）；二级来源行＝固定缩进 45.45px 起引导点、整行右对齐；小资料盒＝浮动标签框（99.5×50.6px，边 1.8px）+ 两行缩进正文（续行缩进 21.47px）；组间空行、标题字距按标定值。行内为弹性结构 `[主文][OCR 引导点串][点线填充][右对齐尾块]`：引导点串按 点数×标定点距 定宽、过宽时 flex 收缩并 `clip-path` 裁短，点线填充弹性伸缩，彻底替代此前按字数估算微收字距的补丁（p3 原先 3 行溢出全部消除，任何行都不越版心）；OCR 点串与填充共用同一套点阵（同点距、同直径、同相位），OCR 点字符原样保留在 DOM（透明文字，可选中/复制/守恒）。
  - 页码水平锚点：`.pageno.left/.right` 从纸张边（`left:0/right:0`，贴纸角、比原书偏外约 112px）改为版心边（`var(--pl)/var(--pr)`），恢复 v1.0「页码钉在框底」规则；左右按奇偶不变。
  - 验收：全册 168 页 / 5,001 行 / 101,427 字 **0 mismatch**；p2 29 行 392 字、p3 23 行 388 字与解析结果逐行一致；DOM 四零审计全 0（`dom_audit.py` 选择器补入 `.toc-row/.toc-box`），p3 为全册最满页（填充 100.1%，末行行盒底与页码顶齐平、墨迹仍留 8px 间隙，与原书紧贴页码一致）；Chrome 2× 截图与高清扫描逐区对照：题名字号与黑体粗细、二级缩进/右对齐、点线、小资料框位（渲染 121.3–220.6×442.6–493.2 对扫描 120.6–220.0×442.1–492.7）、组间空行、「目　录」字距均对齐。遗留观察（未改，待定）：页码字形仍按既有约定 `·NN·` 0.72em（原书「· 2 ·」带空格且略大），如需一致再统一标定。
- **工作台 v7 字体预设与寒蝉锦书宋全版本（2026-12-31）**：默认预览预设改为「2. 霞鹜新致宋（书刊正文宋体）」+ 字重 900；`weightSel` 选项加中文标注（400 常规 / 700 粗体 / 900 特粗），首屏 CSS 默认值与 JS 同步。新增 `tools/build_chill_fonts.py`：从 `ChillJinshuSong_v2.0.zip` 只读提取 GB / Pro 两个系列共 15 个版本，按「GB2312 全字 + 全册用字 + ASCII + 常用标点」7548 字子集化为 woff2 存 `notes/_fonts/chill/`（合计 25.85MB，原 250MB+ OTF 不落盘），清单 `manifest.json` 驱动 `restore_full_book.py` 动态生成 15 条 `@font-face` 与 13–27 号字体预设：GB Light/Regular/Medium/TextRegular/TextMedium/Bold/Heavy、WideRegular/WideBold、CompactLight/CompactRegular/CompactBold、Pro Regular/Soft/Italic。字体总览样本行改为优先取当前页正文最长 `text` 行（不再对封面页只显示单字「摘」）。Chrome 实测：默认 `neozhisong + 900` 生效、27 个字体选项、0 JS 报错、寒蝉 Regular 整页无缺字、全册守恒与 DOM 验收不变。（**2026-12-31 晚已按要求移除该字体**：删除 `notes/_fonts/chill/`、`tools/build_chill_fonts.py` 与工作台内全部相关 `@font-face`/预设，字体预设回到 12 个；重渲染后守恒、DOM 四零验收不变。）
- **封面页（PDF 第 1 页）专用还原（2026-12-31 夜）**：封面此前被旧 `_page_class` 误降级为 `back-matter`（无页码但存在 image 块 + 正文行），渲染成堆叠的 `image-line`/`title`/`bm-line` 全左对齐，与原书四要素纸面居中差异巨大。
  - 分类：`_page_class` 末尾新增封面判定——无页码且 `p.get("page")==1` 并含 `doc_title`/`image` 块 → `cover`；其余无页码页维持原 `back-matter` 逻辑。封面页不参与正文版式/占位统计。
  - 槽位（`inverse_layout.cover_slots`）：`mast`=image 块行（无 image 时退页顶 40% 内 1–2 字短行）、`title`=doc_title 行（多行取最长）、`aff`=其余 ch 行中 y 中心 <0.68H、`imp`=y 中心 ≥0.68H；seal 重复行不进槽，保留为原位置锚点。
  - 标定（`_calibrate_cover`，扫描灰度墨迹实测一次写入规则）：刊头墨迹带高/带中心/两字心距/字宽→字号与 `scaleX` 压缩比；主标题整行墨迹高宽→字号、逐字步进、`k`；署名同（长楷 16 字格被压窄 `k≈0.69`）；出版社横线（行墨量 ≥0.6 峰值的顶段：top 901.21 / 厚 1.69 / 宽 248.08）与横线下行草字标（列投影 ≥6px 间隔聚字簇，本册 7 簇；簇数==字数取簇心均差为步进，否则宽/字数）。字体选型：刊头/署名系统 KaiTi、主标题 SimHei 700、出版社字标内嵌 LXGWWenKaiGB；为匹配原书墨重按 `COVER_FONT_METRICS` 的 `*_stroke`（0.03/0.02/0.02/0.03em）纳入墨迹公式（描边居中于字廓，有效比 = 字体墨迹比 + stroke），字号再除 `glyph_scale` 保持全局字形倍率一致。
  - 渲染（`_render_cover_page`）：`frame.cls-cover` 绝对定位、四要素全部锚定纸面水平中心（不跟随扫描漂移）；逐字等格 `flex:0 0 步进px` 复现原书逐字步进，字形 `scaleX(k)` 调宽高比；出版社为字标上方独立横线 + 逐字等格字标；所有字符保留 `.cov` 节点 `data-quad/data-txt/...`，接入点击高亮、复制文本与 DOM 审计（`dom_audit.py` 选择器加 `.frame > .cov-el`）。原 `.cls-cover .frame` 祖先选择器错误一并修正为 `.frame.cls-cover`。
  - 验收：全册守恒不变（168 页 / 5,001 行 / 101,427 字 / 0 mismatch；flow_lines 3999、table_lines 136、pageno_lines 166、anchor_lines 700）；封面统计 5 flow + 2 anchor = 7 行、40 字，pred_height 921.49、fill 0.877、gap 129.3；DOM 实测 p1 `class=cover` 无越纸/压页码，全册四零；Chrome 1:1 测试页实测墨迹对扫描：刊头 y 217–266（目标 217.13–265.31）、标题 299–324×289–495（目标 cy 310.76 / 高 24.63 / 宽 206.01，实测 cy 311.5 / 高 25 / 宽 206）、署名 373–399×243–551（目标 cy 385.1、宽 311.74）、横线 y 901–903×269–517、字标墨迹 904–920（目标 903.4–921.5）。扫描噪点（封面边缘斑点、右侧扫描黑边）不复刻。遗留：出版社字标原书为行草书法，系统/内嵌字体只能近似（LXGW 文楷 + 描边，形态与笔画粗细仍有差异）；署名与刊头笔画细节为楷体近似。

- **非文字元素（图版/图注/无框清单表/整版旋转照片/电子元数据页）还原（2027-01-01）**：全册盘点 168 页只有 p36（漫画+两行图注）、p71（整版旋转照片+竖排图题）、p59/p111/p112/p114（7 张原生表 + p112 一张 MinerU 整表漏检的无框半表 16 行）、p127（equation 块实为出处两行）、p113 等 header 标签、p167（code 元数据页）。逐类定位共同根因后统一实现，不逐页打补丁：
  - 标定（`inverse_layout.py`）：① 表格字号 `table_font_px=18.29`（只用纯汉字表格行字格中位 83.9×0.218；此前混入数字列/分散对齐行导致偏小），行距 `table_line_height_px=28.83` 并逐表记入 `table_block_line_height_px`（p59 多行折行 26.43，其余 29.3–29.6）；② `nontext_orphan_lines()`：未归属原生块的高置信（≥0.90）非空人读内容行才算内容（p36 图注 2、p59 列头 2、p112 半表 16），其余低置信碎片仍为噪声锚点；③ 电子元数据 code 块：`code_font_px=17.46 / code_line_height_px=21.04 / code_left_px=87.2 / code_top_px=74.56`（由 code 行视觉行距中位与行框左上角实测）；④ header 版式分类（扫描墨迹）`header_box=[23,59,128,149] / header_heavy=[113] / header_kai=[164]`；证据写入 `rule.table_evidence`。
  - 图版（`restore_full_book.py`）：原生 image 块按自身 bbox 从原扫描裁图存 `notes/full_book_fig/`，图版是内容本体，按扫描尺寸/位置居中或绝对定位（`.fig-plate`）；p36 漫画居中 + 图下两行居中图注（高置信孤儿行归宿主 image 块，英文行按拉丁字符占比用小一号 `.fig-cap.en`）；p71 整版照片旋转 90° 摆放，右侧竖排图题由未归属且高远大于宽的竖排 OCR 行归属到图块，字句取原生 image 块 text（不纠 OCR 垃圾字），`rotate(-90deg)` 贴图右缘、`fig-weight:400`。该 OCR 竖排行仍留锚点（守恒不丢字）。
  - 表格：全部改为**无框清单式**（去掉旧灰框线/满宽百分比列宽）：`parse_table_rows/_grid_place/_repair_side_by_side/build_table_fragment` 一次解析重建——① 值列按内容判定（列≥1、≥60% 含数字且字长中位≤14）右对齐 `td.tbl-r` 且 `vertical-align:bottom`（修复旧选择器优先级低于 `td` 规则导致值列未底对齐、与多行题名错位），题名列 `td.tbl-l` 悬挂缩进 1em（首行齐列左缘、折行缩进 1em，与扫描实测一致），逐表行距 `--tblh`；② 分散对齐表（扫描观测≥75% 纯汉字行字距比≥1.3，如 p111 能源占比）首列 `td.tbl-c` 分散对齐，短词列的题名列宽由 `(最长字数+1.8)字` 与值列右侧长题头起点共同定界；③ 2 字短词按该表自身扫描观测（2 字题名墨迹宽≥3 字宽才启用）用 `.lbl2` 两端拉开到 3.6 字（p111「国内」、p112「总计/发电」，p114「海湾」保持紧凑不误拉）；④ 单格跨列说明行/表注/冒号结尾引入行剥离为 `tbl-headline/tbl-noteline`（左对齐/居中/贴值列右对齐），不参与定宽；⑤ 4 列并排双清单（p59 左民用/右军事）按列序号重新配对修复 MinerU 行错位；`table-cap` 黑体粗体分左右半区（民用/军事栏头）；⑥ p112 第 4 节 MinerU 整表漏检的 16 行无框表由孤儿内容行按最大水平间隙分左右列、按行 y 近邻配对合成两列「条目→数值」表（`synthetic:true`，`table_blocks` 7+1=8）；⑦ 表宽=数据行扫描墨迹跨度（上限版心）居中，列宽固定布局。修复 `td.tbl-*` 修饰类被 `.native-table table.tbl td`（更高优先级）覆盖 padding/vertical-align 的系统性问题。
  - 附录小节题与标签：`merge_title_rows` 早已把编号小节题/附录条目标为 `compact`，但 CSS 与 `section` 一律居中并逐字铺开，导致 p111–113「1./2./3.」「附录一：」被居中分散——`compact` 改为左对齐整行文本（不逐字铺格），「附录X：」用黑体粗字 `pthead`（1.12×fs×gs）；`hdr-heavy` 统一同号 1.12×fs×gs（p113「附录二：」从 17.4px 调到 20.5px 级，墨迹宽对齐 66.9px 扫描实测）；p164 楷体栏题字距由 0.22em 改 0.03em（扫描 12 字墨迹 248px）、字号 1.06×。
  - p127：`equation` 块实为出处小字（`(摘译自…复 / 旦大学…译）`），旧逻辑 `if bt in {"footer","equation"}: continue` 整块丢弃只剩下半句——现按 `is_small_block` 判为小字行进入正文流（行级计数不变）；p25 公式噪声 header 仍不入流。
  - p167 电子元数据（code 块）：`SimSun/NSimSun` 等宽、`white-space:pre-wrap`、同排碎片（「书名…期」+「（总第一期）」）按行 y 合并为一行并按 OCR 横向间隙补空格，行高/字号/左上锚点用 `--cdlh/--cdf/--cdl/--cdt`，`.cls-metadata .frame` 定位纸面左上、白底无衬底（8 视觉行 = 扫描 8 行）。
  - 守恒与验收：全部新增渲染仍 1:1 消费原 OCR 行级字符——TOTALS `ocr_lines 5001 = flow 4002 + table 152 + pageno 166 + anchor 681`、`ocr_chars 101427`、`mismatch 0`、`CONSERVATION_MISMATCH_PAGES []`；`dom_audit.py` 四零（越纸/压页码/脚注压页码/正文撞脚注全 0，新增表格/图版节点均带 `.native-table` 被审计覆盖）；逐页 1:1 截图对照 p36/59/71/111/112/114/127/167/23/113/164 通过。遗留：正文里 `paragraph_title` 的大字号题头（p111「美国的能源和石油是否短缺？」、p113「世界石油工业和能源卡特尔」、p128/p149 等）仍沿用既有「文中标题与正文同号加粗」规则，字号/字距小于扫描原书，待后续统一标题分级时再标定。


## 6. 已否决路线（不要重做）

1. 为「无 AI」砍掉 MinerU 自带 VLM / Layout / seal / Table / MFR —— 用户严厉纠偏，模型自带能力全开。
2. 用扫描块坐标绝对定位复刻页面歪斜、裁切偏移、字号漂移 —— 扫描坐标不是版式标准。
3. 把 OCR 后副产品当「事前预分类」、用主观标签算 P/R、把正确印章/头像称误报 —— 全部撤回。
4. `text-align-last: justify` / `flex space-between` 做两端对齐 —— 预览不生效或拉扯字距；改为逐字固定字符格 + 标点压缩。
5. `Noto Serif SC 600` 正文 —— 横画细如线、衬线尖锐，用户否定。
6. CSS `-webkit-text-stroke` / PDF `2 Tr` 补墨 —— 前者使 PDF 文字层逐字重复，后者被 PDFium 钳成黑块；改用真粗书宋字体本身。
7. 双层 PDF（原图叠隐藏文本层）—— 不满足需求。
8. 复杂四层溯源证据链、双向索引、manifest 工程 —— 用户明确只要「点击行 → 高亮原图 quad」的轻量溯源。

## 7. 下一步

按 `MILESTONE_V1_RULES.md` §6 的 SOP 选下一册实际工作：跑全功能扫描 → 抽完整原生行级数据 → 一次标定还原 → 按验收清单核对行数/字数/右边缘/垂直偏差/溯源 → 记录偏差并按需修订 v1.0 规则。**不改规则去迁就单页异常，不把某一册的标定常量写死到全库。**

**夜间预跑产物（2026-12-29 17:59 → 2026-12-30 06:15，全部完成）**：`tools/overnight_precompute.py --series "摘译,朝霞,学习与批判"` 跑完三个系列 **96/96 册**（摘译 27 / 朝霞 33 / 学习与批判 36），**10,384 页 / 434,414 行 / 8,841,161 字，0 失败**，可直接取现成 `full_ocr.json` 做③④，不必等模型。索引 `analysis/overnight_index.json` / `analysis/overnight_progress.jsonl`，日志 `logs/overnight.log`；产物 `runs/O_*/unpacked/middle_json.json` 与 `exp_overnight/O_*/full_ocr.json`（`scan` 图同目录，schema 与主线一致）。`tools/fix_overnight_data.py` 全册复验 0 完整性问题（页数/行数/字数/scan 路径全一致）。若后续再补其他系列，带 `--series` 参数重跑即自动跳过已完成册。

## 8. 文档索引

- 本文件：交接入口、命令、现状、雷区
- `docs/MILESTONE_V1_RULES.md`：完整规则、数据契约、算法、验收基线、实际工作 SOP、历史留档索引
- `docs/REQUIREMENTS.md`：历史需求定义（已归档，现行规则以上述两份为准）
- `notes/full_restore_compare.html`：残缺样册 A 对照工作台（历史基线）
- `notes/full_book_compare.html`：**完整册 B（168 页）现行对照工作台**；验收图 `notes/full_book_check.png`

## 9. 跨册参数化 + 第二册全流程（2027-01-01，提交 03a6dba，快照 0005/0006）

**可复用性改造**：`SCALE` 不再写死 0.218（`scale_for_pages(pages)` = VIEW_W/中位扫描宽，第一册 0.21795 / 第二册 0.226448）；`restore_full_book.py` 增加 `configure(run_id, title)`（第一册保持 `notes/`+`analysis/` 根路径，其他册写 `notes/<run_id>/`+`analysis/<run_id>/`，标题从 PDF 名推导）；`dom_audit.py`/`checkpoint.py` 支持 `--book`；新增一键入口 **`tools/run_volume.py <pdf_rel>`**（扫描→抽行→渲染→审计→打印守恒，第二册扫描早已落盘全程 ~3 分钟、零 GPU）。

**第二册 O_1975_2_bc8e7510（摘译 1975 第 2 期，169 页）系统性根因修复**（全部为全册规则，非逐页补丁）：
1. 图块行泄漏：地图页图内标注行被 `rendered_buckets` 标记已渲染但从未计数 → `consumed_ids` 实际消费才标记；非封面图块行自动落锚点。
2. 一页多 index 块目录重复渲染 → `toc_res`/`toc_unit_owner` 页级解析一次、单元按 y 归属。
3. `cls` 变量遮蔽 → `cap_cls`。
4. 目录三层间距（条目/篇间/节间）混测 → 双峰守卫 `_two_means` 拆分 `toc_pitch`/`toc_group_gap`（第一册单峰走旧口径不变）。
5. 同页混排字号区 → 块级档位（块内 ≥2 行 ≥8 字 cw 中位就近归属 dense/normal）。
6. 块级行距实测（诗页/紧排）；窄栏块不加 justify 拉伸。
7. 双栏诗页 `verse2col`、图文并排页 `sidecol` 页级特例类（`_render_vcol` 栏流）。
8. **文中标题上下空白逐题实测**（本轮核心）：`.frame` 是 flex 流 **margin 不折叠**，相邻空白必须只归属一侧——归属规则：题行与下邻行空白归本题 `mb`；上邻是 ptsec 题行或 doc_title 则本题 `mt=0`（防双计），上邻是正文行则实测中线距−行距，clamp [0, 2×行距]；页面首个流元素的题实测框顶→题顶并扣半行距 `(body_lh−body_fs×gs)/2`；无干净邻行回退全书标定值。`data-mt/data-mb` 进 DOM，`pred_h` 优先解析。
9. **栏头在大标题上方**（第二册 p4/24/107/114）：doc_title 页框顶=标题位，栏头入流把整页推低 35-77px → 改为扫描位绝对定位 `hdr-afloat`（不占流、计锚点桶、pred 不计）。
10. 压页码审计判据升级：元素级 JS 跟踪与页码矩形水平相交元素的 max bottom（`pnBottom`），消除整版照片贴页码误报。

**验收**：第一册 5001 行/101427 字 mismatch 0、四零保持（抽查 p13 标题页无回退）；第二册 4988 行/99160 字 mismatch 0（flow 4031+table 36+pageno 164+anchor 757）、四零达成（越纸/压页码/脚注压页码/正文撞脚注全 0）；目视复核 p2/45/51/67/70/114 逐行对齐。pred 前向估算对 p59（混排字号页，估 20.5px 实际贴合）/p140/141（1px）仍偏保守，DOM 实测为准，记为已知限制。

**遗留**：① 正文大型 `paragraph_title` 题头字号仍偏小（标题分级待统一标定，第一册遗留）；② MinerU 把部分花边框栏头（如 p45「人物志」、p51「关于战争问题」）分类为 `paragraph_title`，按 ptsec 渲染丢失花边框（栏头样式标定只覆盖 `header` 块）；③ `pg_harness2.py` 里纸张尺寸硬编码为第一册值，仅诊断用不影响主线。

## 10. 元素重叠自检 + 左右分栏页修复（2027-01-01，提交 d0d7b4e）

**审计升级**：`dom_audit.py` 新增页内两两元素相交检测（流内文本、图版 fig-plate、栏流 vcol、sidecol 旁栏层；锚点/印章为合法扫描位覆盖不参与；文本-文本阈值 20% 面积、文本-图版 5%）。修复了一个静默失效 bug（`B.top` 应为 `B.r.top`，NaN 使全部比较为假）。判据从四零升级为五零（+元素重叠）。

**根因修复**（全册规则，非逐页补丁）：
1. **verse2col 误判**（P21）：x0 双簇把「段落首行缩进」当成第二栏，左栏 15 行与"右栏"10 行同 y 交叠 → 文字互叠。判据补栏间沟：左簇右缘中位数 < 右簇左缘最小值才成立（P44 真诗页交叉 8% 通过，P21 缩进行与正栏共右缘、交叉 93% 拒绝）。
2. **sidecol 从未跑通**：成员块注册代码缺失（触发即 `min()` 崩溃），且判据过苛（0.5cw 旁栏缓冲 + 全部文字块须在旁）——P21 一直被 verse2col 误判顶着，P71 因图上方通栏块不满足而走普通流、右栏窄行全宽渲染压图。重写为：旁栏块（缓冲放宽 0.1cw、行数 ≥6 门槛）按**扫描位逐行绝对定位**进纸面层 `sidecol-abs`（与 fig-plate 同基准、每行独立定位零累计漂移），图上/下方通栏块留正文流；旁栏行计入正文桶，side_layer 不占守恒锚点数（1:1 锚点假设不破坏）。
3. `cols2` 补显式高度（vcol 为绝对定位子栏，此前流预留恒为 0）。

**影响面预演**：新判据在两册模拟仅命中 P21/P71，第一册零命中。**验收**：两册守恒 mismatch 0（第一册 5001 行、第二册 4988 行）、五零审计全过；目视 P21（左栏文+右整版照片）、P71（图左文右军事对比图）、P44（诗页双栏回归）全部与扫描一致。

## 11. 撤回扫描位绝对定位 + 覆盖全元素的重叠审计 + 封面多行修复（2027-01-01，提交 6e8cb5d）

**用户质疑触发的纠偏**：上一轮 sidecol 采用「按扫描位逐行绝对定位」，违反最高口径「扫描坐标只做对齐/分类/溯源，不作版式位置」；且重叠审计漏检 `.cov-el`，封面 P1「2」「1 9 7 5」与书名同槽全叠（第一册 aff 仅一行故未暴露）。

**正确处理**：
1. 先补全重叠审计覆盖全页可见内容元素（`.frame` 内文本/表格/图版/栏流 + `.cov-el`/`.hdr-afloat`；锚点默认隐藏不参与），再跑两册拿真实清单——仅 P1 一页重叠，第一册零重叠。教训：审计报零必须先拿已知坏页验证检测器，再信结论。
2. **sidecol 回归流内栏流**：与 `verse2col` 共用 `cols2/vcol` 机制，扫描坐标只用于分栏归属、栏宽/缩进与实测行距；栏内按流排（`top_override=0`），图上/下方通栏块按块序正常穿插；`cols2` 高度=栏内行数×实测行距（纯流内容高，不含尾行距、不掺扫描 y 跨度）。P71 实测：4 行通栏正文后流 y≈282.6、扫描旁栏首行 y≈281.3，天然吻合，无需绝对定位。
3. **封面 aff 多行逐行标定**：`cover_aff_lines` 逐行量墨迹高/宽/中心距，渲染时行内 style 覆盖 `--cvafs/--cvaadv/--cvak/top/height`；单行册与旧标量口径完全一致（第一册零回退）。纯数字行用 Chrome 100px 实测 KaiTi 数字墨迹比（高 0.68、逐字宽 0.21-0.47、间隔 0.627em），替代汉字比 0.89/0.99，修复「2」「1 9 7 5」字号偏小、横压至 0.5 的问题。
4. **方案选择依据**：备选 CSS Grid 并排会把整版图版改入流，牵动全库图页分支、回退风险大，否决；流内栏流与既有诗页同源、零新增坐标系，为当前最优。

**验收**：两册守恒 mismatch 0（第一册 5001 行、第二册 4988 行）、五零审计全过（含全元素重叠）；目视 P1 封面、P21 左栏文+右照片、P44 诗页双栏、P71 图左文右全部通过。

## 12. 移除失效的「异常反查」（2027-01-01）

**用户反馈**：正常页被大量标红，真正有问题的页却标不出来，怀疑该机制本身没写好。

**根因核验（不是实现小 bug，是判据基线失效）**：`inverse_layout.audit_layout()` 用早期「前向占位估算」`pred_height_px` 计算 `gap_to_pageno_px` / `fill_ratio`，再以 `gap < 8px`（紧贴页码）、`fill < 0.62`（稀疏）等阈值判异常。渲染器后来升级为逐题实测空白、流内栏流、块级行距之后，这套估算模型从未同步，与 DOM 实测五零审计完全脱节。实测：第一册 168 页标红 8 页；第二册 169 页标红 87 页，其中 78 页仅因 `gap < 8px`。同期两册 DOM 实测五零全过（含全元素重叠），P1 封面叠字 / P21 / P71 等真实问题均非该清单所报。

**处理（全链路移除，不留残留）**：
1. `tools/inverse_layout.py`：删除 `audit_layout()` 及全部 `anomaly` / `diagnosis` / `overflow_pages` / `anomaly_pages` 逻辑，`inverse_layout.json` 回归纯标定规则与证据。
2. `tools/restore_full_book.py`：移除工作台中 `ANOM` 集合、页索引与缩略图卡片红框、筛选「异常反查页」、页内异常警告条、概览统计与文案、`AUDIT` 打印；验收唯一权威为 `full_book_check.json` 守恒 + `dom_audit.py` 的 Chrome DOM 实测。
3. 顺手修复 `tools/run_volume.py` 第 3 步残留的 `--html-only`（会让新册工作台缺原书页图），改为完整渲染。
4. `README.md` 同步删除相关描述；历史 WORKLOG 条目保留原样作为过程记录。

**验收**：两册完整重渲染 + DOM 审计。第一册 5001 行 / 101427 字，第二册 4988 行 / 99160 字，均 mismatch 0；两册五零全过（越纸/压页码/脚注压页码/正文撞脚注/元素重叠均为 0）；`notes/full_book_img` 168、`notes/O_1975_2_bc8e7510/full_book_img` 169；工作台与 `inverse_layout.json` 中 `anom` / `异常反查` 零残留。

## 13. 最高标准全册共同根因优化 + DOM 审计升级七零（2027-01-02）

**触发**：用户要求「按最高标准把你确认没有问题的地方都进行优化」。坚持系统性根本解决，不按单页打补丁；同时严格区分全册恒定规则与合法特例，不把个别特例升级为全局规则。

**全册共同根因与统一修复**：
1. **doc_title 页流起点错置**（第 9 节遗留的 `top_px = title_top_px if has_doc_title else frame_top_px`，隐含「大标题永远是页首元素」）：全册统一 `top_px = rule["frame_top_px"]`，大标题的天头下沉改由标题自身 `margin-top` 按实测墨迹顶归属。根治第二册 P51/P74/P80 等「标题前还有正文/出处」页整页被下推约 93px 的问题；第一册无此类页，零回退。
2. **撤除 `.hdr-afloat` 扫描位绝对定位**（第 9 节引入，违反「扫描坐标只作对齐/分类/溯源，不作版式位置」）：栏头统一回正文流。被顶到标题上方的 3 个栏头自然进入正文流，守恒桶从 `anchor` 回归 `flow`（第二册 flow 4031→4034、anchor 757→754，总数与 mismatch 0 不变）。
3. **花边框栏头样式扩展**（第 9 节遗留②）：`inverse_layout.header_styles` 从仅 `header` 块扩展到 `paragraph_title/text` 的天头单行短行（单行、≤10 字、y<0.28 页高、宽<0.4 页宽），键改 `f"{page}:{index}"` 避免与页级键冲突；由 `_header_label_style()` 扫描四边花边带客观分类。渲染端新增 `hdr-inline` / `hdr-ptsec`，流占位固定为 `body_lh` 并保留 `_pt_margins()` 实测空白归属，避免推低正文压页码。恢复 P45「人物志」、P51「关于战争问题」、P114「中东问题」、P163/P165 等花边框栏头。
4. **居中署名/落款块全册建模**：新增 `is_centered_short(l)`（版心内居中短行、宽<55% 版心、中心 ±2.5% 版心、无句读与 `&`）；`emit_cells(center=True)` 按扫描实测宽与标称字格宽标定 `tracking`（仅度量、非绝对定位）；连续单行同类 `text` 块合并渲染视图（不改原始 lines/blocks 与守恒计数），根治 MinerU 把同一出处拆块导致的对齐撕裂；`is_centered` 优先于 `is_small_block` 小字几何兜底。
5. **流高统一**：抽取 `_frag_height(frag)`，标题前空白归属与渲染占位预测共用一套流高口径（新增 `hdr-inline`/`hdr-ptsec`、`data-mt`/`data-mb`、`fig-plate` 零占位）。

**DOM 审计从五零升级七零**（`tools/dom_audit.py`）：新增 JS 采集 `.frame > .line[data-bbox]` 的 `top` 与字格首末 span 中心 `cx`，新增两项硬判据：
- `居中块偏心`：大标题后署名/落款区，扫描几何居中而 DOM 字格中心偏离版心中心 >4px（限定范围以排除 OCR 截断出处续行的合法特例）；
- `标题前错推`：`has_doc_title` 页扫描首行在标题带以上，但 DOM 首行被整体推到标题带起点。

**检测器可信度验证（铁律：改完先用已知坏页验证，再信零告警）**：用改前快照 `0009/0010` 重跑新审计器，基线命中：
- 第一册 `居中块偏心 [30,42,56,60,62,98,100,142,150,158]`、`标题前错推 []`；
- 第二册 `居中块偏心 [20,24,36,60,74,80,94,116,128,143]`、`标题前错推 [51,74,80]`。
改后两册七项全空，证明检测器有效且改动命中根因。

**验收**：两册完整重渲染 + Chrome DOM 七零审计。第一册 168 页 `5001 行 / 101427 字`（flow 4002 / table 152 / pageno 166 / anchor 681）、第二册 169 页 `4988 行 / 99160 字`（flow 4034 / table 36 / pageno 164 / anchor 754），均 `mismatch 0`；两册 `越纸/压页码/脚注压页码/正文撞脚注/元素重叠/居中块偏心/标题前错推` 全空。目视终验并排图：第一册 P1/P42、第二册 P1/P21/P71/P45/P51/P80/P114/P165 均无回退，P1 封面无叠字、P71 左图右文无重叠、P80 上半正文/出处居中/标题定位/署名居中显著改善。

**遗留**：正文大型 `paragraph_title` 题头字号仍偏小（如第二册 P165「苏修打着研究汉学的幌子猖狂反华」扫描为大号题，还原仍按 `ptsec` 小号），属标题分级统一标定专题，不在七零检测范围内，留待后续独立处理。
