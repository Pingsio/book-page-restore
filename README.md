# book-page-restore

把扫描书刊还原成**一页对一页、可逐行核对**的 HTML 页面，并把原扫描件并排放在旁边对照。

以 [MinerU](https://github.com/opendatalab/MinerU) 4.4.6 `standard` 全功能扫描产物为唯一输入，用**全册一次标定的版式规则**正向生成还原页。扫描之后**零新增 AI 模型、零纠错、零剔噪、零逐页自适应、零跨页合并**——还原结果完全由确定性程序规则产生，任何一行都能点回原扫描定位。

> 研究型工程（Python 脚本 + 本地 HTML），不是开箱即用的库。当前只在少数几册中文书刊上做过全链路验收，见下方「已验证基线」。

## 它解决什么问题

扫描件的坐标自带倾斜、漂移、缩放误差，拿单页坐标直接复刻只会把歪斜一起抄回来；但同一册书里，字格宽、行距、天头地脚、页码位置、标题间距在几百页上是**恒定**的。于是工作流分两段：

1. **逆向标定**（`tools/inverse_layout.py`）：对整册扫描几何做稳健统计（中位数/分位），一次还原原书的排版参数——版心、常规/密排两档字号与行距、天头、页码顶、标题下沉与字号、文中标题留白、脚注小字、段首缩进等。输出 `analysis/inverse_layout.json`（含证据、样本量与逐页占位诊断）。
2. **正向生成**（`tools/restore_full_book.py`）：只按这套规则渲染所有页的 HTML；扫描坐标只用于跨源对齐、结构分类和点击溯源高亮，**不作为版式位置**。字格用固定 px 步进，字形大小由独立的 `glyph_scale` 倍率微调（默认 `0.927`），两者解耦，调字形不会破坏版心、换行与行距。

然后生成单文件对照工作台：原扫描 ⇄ 还原页并排，点击任意行/表格/锚点在原图上高亮对应字框；内置 12 档字体（7 款内嵌开源字体 + 5 款系统字体）、字形倍率滑块、全册 168 页缩略图总览、噪声锚点开关、本页文本复制。

## 数据契约

- **MinerU `middle_json` 原生块**（段落/表格/图片/页码块）是全量结构真值；
- **PP-OCRv6 ch / PP-OCRv4 seal 行级 quad** 是检测观测，可能漏检孤立小字（如页码）；
- 两者经 `inverse_layout.reconcile_block_lines()` 做一次确定性归一：对行级零命中的文本块补一条 `origin="block"` 溯源行（quad = 块框），不改原始数据、幂等。补行信息在页指标与 JSON 里显式可见，作为 OCR 级反查线索。

## 仓库结构

```
tools/            全部脚本（标定、渲染、抽取、验收、早期实验）
  inverse_layout.py         逆向标定 + 占位诊断 + 异常反查（无渲染副作用）
  restore_full_book.py      正向渲染全册对照工作台与验收 JSON
  dom_audit.py              Chrome headless 实测全册 DOM（越纸/压页码/重叠/填充/字号）
  extract_full_ocr*.py      MinerU 扫描 → 结构化行级原始数据
  run_exp.py / entry.py     MinerU 执行器与 entry_points 调度
  lab_common.py             公共环境（LAB / SOURCE_ROOT / RUNTIME / 子进程）
  make_*.py / eval_*.py     早期对照样张与评估脚本（历史保留）
docs/             方法论文档与开发记录
  MILESTONE_V1_RULES.md     规则基线：数据契约、算法、验收口径、新册 SOP
  WORKLOG.md                开发记录（v1 → v9 每步改动与实测数据）
  REQUIREMENTS.md           需求演进（历史归档）
  REPORT.md / NOISE_REPORT.md / ROUTE_REPORT.md / REMAKE_REPORT.md  早期实验报告
config/           MinerU 配置与实验定义（本机路径，需按自己的目录改）
```

`runs/`、`exp_*`、`notes/`、`analysis/`、`logs/`、`samples/` 都是运行产物或含原书内容的目录，已写入 `.gitignore`，不入库。

## 环境与依赖

- Windows 11，实测 RTX 4060 Ti 16GB / 32GB RAM；Python 3.10+（开发用 venv，子进程统一 `python -I` 隔离模式）。
- `pip install -r requirements.txt`。MinerU 的模型/缓存目录、venv 位置在 `tools/lab_common.py` 里配置，默认沿用本机 `E:/F/_runtime`，可用环境变量覆写：

| 变量 | 用途 | 默认 |
|---|---|---|
| `PAGE_RESTORE_SOURCE` | 源 PDF 库（只读） | `E:/F/资料库` |
| `PAGE_RESTORE_RUNTIME` | venv / 模型 / 临时目录 | `E:/F/_runtime` |
| `PAGE_RESTORE_CHROME` | `dom_audit.py` 用的 Chrome 路径 | 系统默认安装路径 |

`config/mineru.yaml` 与 `config/exp_*.json` 里的路径、文件名是作者本机的书库相对路径，换机器需要改成自己的。

## 主链路（三步）

```bash
# ① MinerU standard 全功能扫描（Layout/VLM/OCR/Table/MFR/seal 全开）
python -I tools/run_exp.py config/exp_g.json

# ② 抽取完整原生行级数据（middle_json 块 + 同套 PP-OCR 行级）
python -I tools/extract_full_ocr.py

# ③ 一次标定 + 确定性还原 + 对照工作台 + 验收 JSON
python -I tools/restore_full_book.py --html-only
python -I tools/dom_audit.py
```

产物：`notes/full_book_compare.html`（双版对照工作台）、`analysis/full_book_check.json`（逐页守恒指标）、`analysis/inverse_layout.json`（标定规则 + 占位诊断 + 异常反查）、`analysis/dom_layout_audit.json`（DOM 实测）。新册次怎么改指向见 `docs/MILESTONE_V1_RULES.md` §7。

## 已验证基线

- **完整册（168 页）**：5,001 行 / 101,427 字，行数与字数守恒 **0 mismatch**；DOM 实测**越纸 0、压页码 0、脚注压页码 0、正文撞脚注 0**；正文填充分位 0.47–0.99；异常反查清单 9 页（p24/36/44/59/71/78/88/165/166），逐页核对均为密排满页、插图/表格页或文章自然结束页。
- **夜间预跑 96 册**：摘译 27 册 + 朝霞 33 册 + 学习与批判 36 册，**10,384 页 / 434,414 行 / 8,841,161 字，0 失败**，证明全功能扫描 + 抽取链路在批量规模上可跑通。
- **规则标定**（168 页本）：版心宽 562.44px、常规档 27 字/行 20.83px / 行距 32.48px、密排档 32 字/行 17.58px / 29.46px、天头 164.59px、页码顶 1050.76px、大标题下沉 91.56px、字形倍率 0.927。
- 早期 10 页样册基线（264 行 / 6,399 字，0 mismatch，右边缘误差 ≤1.89px）保留在 `docs/`。

## 已知限制

- 只在少数中文书刊版式上验证过；标题层级、表格、多栏、插图页、横排/竖排混排没有普适保证，跑新书先看 `inverse_layout.json` 的异常反查清单。
- 没有单元测试套件；验收靠 `full_book_check.json` 的守恒断言与 `dom_audit.py` 的 Chrome 实测。
- 仓库**不含任何原书扫描页、OCR 全文与字体二进制**。工作台依赖的字体（霞鹜新致宋、霞鹜文楷、思源宋体、FandolSong 等）请按各自许可自行下载放入 `notes/_fonts/`；对照预览还需 `notes/full_book_img/`、`notes/full_book_hi/` 里的页面缩略图。
- OCR 的识别错误按口径原样保留，不做纠错；标定只决定版式，不改文本。

## 变更记录与回退

两层记录，各管一段：

| 层 | 记什么 | 在哪 | 怎么看 / 怎么回 |
|---|---|---|---|
| Git 提交 | 代码、配置、文档的每次改动 | 仓库历史（推到 GitHub） | `git log --oneline`、`git show <hash>`；回退用 `git revert <hash>` 或 `git checkout <hash> -- tools config` |
| 版本快照 | 渲染产物（工作台 HTML + 标定/守恒/DOM 三份 JSON） | 本地 `notes/_releases/NNNN_时间.zip`（不入库） | `python -I tools/checkpoint.py list / show / diff / restore` |

每次改完工作台的标准动作：

```bash
python -I tools/restore_full_book.py --html-only   # 重渲染
python -I tools/dom_audit.py                       # 守恒 + DOM 验收
python -I tools/checkpoint.py save "这次改了什么"    # 存档可回看的版本
git add -A && git commit -m "..." && git push      # 存档代码改动
```

快照的 `manifest.json` 里记了对应 commit、工作区是否脏、标定规则（字号/行距/版心/字形倍率等）、守恒统计、DOM 问题计数与各产物 sha256；`restore` 只恢复渲染产物并先备份当前产物，连代码一起回退用 manifest 里给出的 `git checkout <commit> -- tools config`。里程碑版本可以 `git tag vX.Y && git push --tags` 固化。

## 许可

[MIT](LICENSE)
