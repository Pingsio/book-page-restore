"""全册 DOM 实测验收：越纸、压页码、正文/脚注重叠、字号一致性与页面填充率。

规则由 inverse_layout.py 标定，DOM 只做实测，不参与生成决策。
"""
from __future__ import annotations

import json
import os
import re
import statistics as st
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, RUNTIME  # noqa: E402

CHROME = os.environ.get("PAGE_RESTORE_CHROME") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
TMP = RUNTIME / "tmp"


def book_paths(book: str | None) -> tuple[Path, Path, Path]:
    """按册号返回 (html, check_json, out_json)；默认第一册沿用历史根目录。"""
    lab = LAB
    if not book or book == "O_1975_1_8dd9a93f":
        return (lab / "notes" / "full_book_compare.html",
                lab / "analysis" / "full_book_check.json",
                lab / "analysis" / "dom_layout_audit.json")
    return (lab / "notes" / book / "full_book_compare.html",
            lab / "analysis" / book / "full_book_check.json",
            lab / "analysis" / book / "dom_layout_audit.json")

INJECT = r"""
<script>window.addEventListener("load",()=>{
const out=[];
document.querySelectorAll("section.pg").forEach((sec,i)=>{
 const paper=sec.querySelector(".paper");if(!paper)return;
 const pr=paper.getBoundingClientRect();
 const pn=sec.querySelector(".pageno");
 const pnr=pn?pn.getBoundingClientRect():null;
 const pnrX=pnr?[pnr.left-pr.left,pnr.right-pr.left]:null;
 let maxB=0,minT=1e9,maxR=0,fs=new Set();let maxBpn=0;
 sec.querySelectorAll(".frame > .line,.frame > .toc-row,.frame > .toc-box,.frame > .native-table,.frame > .cov-el,.frame > .cols2").forEach(el=>{
  const r=el.getBoundingClientRect();
  maxB=Math.max(maxB,r.bottom-pr.top);minT=Math.min(minT,r.top-pr.top);
  maxR=Math.max(maxR,r.right-pr.left);
  if(pnr && r.right-pr.left>pnr.left-pr.left && r.left-pr.left<pnr.right-pr.left) maxBpn=Math.max(maxBpn,r.bottom-pr.top);
  if(el.classList.contains("cells"))fs.add(getComputedStyle(el).fontSize);
 });
 const fn=sec.querySelector(".fn-zone");
 // 重叠自检：全页可见内容元素（锚点 .anchor 默认 display:none 为溯源层，不参与）
 const els=[];
 sec.querySelectorAll(".frame > .line,.frame > .toc-row,.frame > .toc-box,.frame > .native-table:not(.fig-plate),"
   +".frame > .cols2 > .vcol,.frame > .fig-plate,.cov-el").forEach(el=>{
   const st0=getComputedStyle(el);if(st0.display==="none"||st0.visibility==="hidden")return;
   const r=el.getBoundingClientRect();if(r.width<1||r.height<1)return;
   els.push({el,kind:el.classList.contains("fig-plate")?"image":"text",r});
 });
 const ovs=[];
 for(let a=0;a<els.length;a++)for(let b=a+1;b<els.length;b++){
   const A=els[a],B=els[b];
   if(A.el.contains(B.el)||B.el.contains(A.el))continue;
   const ia=Math.max(0,Math.min(A.r.right,B.r.right)-Math.max(A.r.left,B.r.left));
   const ib=Math.max(0,Math.min(A.r.bottom,B.r.bottom)-Math.max(A.r.top,B.r.top));
   if(ia<=3||ib<=3)continue;
   const area=ia*ib,minA=Math.min(A.r.width*A.r.height,B.r.width*B.r.height);
   const thr=(A.kind==="image"||B.kind==="image")?0.05:0.20;
   if(area>thr*minA)ovs.push({a:A.kind,b:B.kind,ia:+ia.toFixed(0),ib:+ib.toFixed(1),frac:+(area/minA).toFixed(2)});
 }
 const lines=[];
 sec.querySelectorAll(".frame > .line[data-bbox]").forEach(el=>{
  const bb=el.getAttribute("data-bbox").split(",");if(bb.length<4)return;
  const r=el.getBoundingClientRect();
  let cx=null;
  const spans=el.querySelectorAll(":scope > span");
  if(spans.length){
   const a=spans[0].getBoundingClientRect(), b=spans[spans.length-1].getBoundingClientRect();
   cx=+((a.left+b.right)/2-pr.left).toFixed(1);
  }
  const item={top:+(r.top-pr.top).toFixed(1),x0:+bb[0],y0:+bb[1],x1:+bb[2],y1:+bb[3],
              c:el.className,cx:cx,t:(el.textContent||"").slice(0,24)};
  lines.push(item);
 });
 out.push({p:i+1,H:+(pr.height).toFixed(1),
  top:minT<1e8?+minT.toFixed(1):0,bottom:+maxB.toFixed(1),pnBottom:+maxBpn.toFixed(1),pnX:pnrX,
  fnTop:fn?+(fn.getBoundingClientRect().top-pr.top).toFixed(1):null,
  fnBot:fn?+(fn.getBoundingClientRect().bottom-pr.top).toFixed(1):null,
  pnTop:pnr?+(pnr.top-pr.top).toFixed(1):null,
  contentRight:+maxR.toFixed(1),
  cellFontSizes:[...fs],
  lines:lines,
  overlaps:ovs.slice(0,12),ovN:ovs.length});
});
document.body.insertAdjacentHTML("beforeend","<pre id=AUDIT>"+JSON.stringify(out)+"</pre>");
});
</script>
"""


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="全册 DOM 实测验收")
    ap.add_argument("--book", default=None, help="册号（exp_overnight/<run_id>），默认第一册")
    args = ap.parse_args()
    HTML, CHECK, OUT = book_paths(args.book)
    TMP.mkdir(parents=True, exist_ok=True)
    base_dir = HTML.parent.as_uri().rstrip("/") + "/"
    s = HTML.read_text(encoding="utf-8")
    s = s.replace("<head>", f'<head><base href="{base_dir}">', 1)
    s = s.replace("</style>", ".pg{display:grid !important}</style>", 1)
    s = s.replace("</body>", INJECT + "</body>", 1)
    probe = TMP / "wb_dom_audit.html"
    probe.write_text(s, encoding="utf-8")
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
           "--window-size=1680,1320", "--virtual-time-budget=25000", "--dump-dom", probe.as_uri()]
    dom = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120).stdout
    m = re.search(r'<pre id="AUDIT">(.*?)</pre>', dom, re.S)
    if not m:
        raise RuntimeError("DOM audit payload missing")
    raw = json.loads(m.group(1).replace("&quot;", '"').replace("&amp;", "&"))

    check = json.loads(CHECK.read_text(encoding="utf-8"))
    # DOM 与标定分别处于缩放/原尺度；取同一坐标系内的实测天头与页码顶
    pn_dom = st.median([r["pnTop"] for r in raw if r["pnTop"] is not None])
    tops = [r["top"] for r, s0 in zip(raw, check["pages"])
            if s0["class"] == "body" and 0 < r["top"] < pn_dom * 0.4]
    z = pn_dom / check["rule"]["pageno_top_px"]
    top = st.median(tops) if tops else check["rule"]["frame_top_px"] * z
    pn_top = pn_dom
    rule = check["rule"]
    center_x = (rule["frame_left_px"] + rule["frame_width_px"] / 2) * z
    rows = []
    for r, s0 in zip(raw, check["pages"]):
        over_paper = max(r["bottom"], r["fnBot"] or 0) > r["H"] + 1
        # 压页码 = 与页码矩形水平重叠的元素越过页码顶（整版图贴在页码旁边不算）
        over_pageno = (r["pnTop"] is not None and pn_top > 0 and r.get("pnBottom", 0) > pn_top + 1)
        fn_over_pageno = r["fnBot"] is not None and pn_top > 0 and r["fnBot"] > pn_top + 1
        fn_overlap = r["fnTop"] is not None and r["fnTop"] < r["bottom"] - 1
        fill = round((r["bottom"] - top) / (pn_top - top), 3) if pn_top > top else 0.0
        # 居中块对齐：扫描几何为版心居中短行的行，DOM 字格中心须落在版心中心（±4px）
        W = s0["width"]
        k = 786.0 / W * z if W else z
        _lh = rule["dense_line_height_px"] if s0["tier"] == "dense" else rule["normal_line_height_px"]
        _dt = [ln["y0"] for ln in r.get("lines", []) if "line title" in ln["c"]]
        dt_y0 = min(_dt) if _dt else None
        off_bad, center_diag = [], []
        for ln in r.get("lines", []):
            if ln.get("cx") is None or "cells" not in ln["c"]:
                continue
            w_px = (ln["x1"] - ln["x0"]) * k
            c_px = (ln["x0"] + ln["x1"]) / 2 * k
            if (0.08 * W * k < w_px < 0.55 * W * k
                    and abs(c_px - center_x) < 0.025 * W * k
                    and not re.search(r"[。！？，、；：&]", ln["t"])):
                off = ln["cx"] - center_x
                if abs(off) > 4.0:
                    center_diag.append((ln["t"], round(off, 1)))
                    # 硬判据只针对「大标题后署名/落款区」：其余居中出处续行可能受
                    # OCR 截断首字影响，留作诊断不扩大为全局规则（防过度泛化）。
                    if dt_y0 is not None and 0 <= (ln["y0"] - dt_y0) * k <= 4 * _lh:
                        off_bad.append((ln["t"], round(off, 1)))
        center_off = off_bad[:6]
        # 标题前内容错推：扫描首行位于标题带以上，但 DOM 被整体推到标题带起点
        title_push = False
        if s0.get("has_doc_title") and r.get("lines"):
            first = min(r["lines"], key=lambda a: a["top"])
            title_push = (first["y0"] * k < rule["title_top_px"] * z - 30
                          and first["top"] > rule["frame_top_px"] * z + 30)
        rows.append({**r, "class": s0["class"], "tier": s0["tier"],
                     "ocr_lines": s0["ocr_lines"], "ocr_chars": s0["ocr_chars"],
                     "fill_ratio": fill, "gap_to_pageno_px": round(pn_top - r["bottom"], 1),
                     "center_off": center_off, "title_push": title_push,
                     "problems": [k for k, v in [("越纸", over_paper), ("压页码", over_pageno),
                                                 ("脚注压页码", fn_over_pageno), ("正文撞脚注", fn_overlap),
                                                 ("元素重叠", r.get("ovN", 0) > 0),
                                                 ("居中块偏心", bool(off_bad)), ("标题前错推", title_push)]
                                  if v]})
    body = [r for r in rows if r["class"] == "body"]
    fills = [r["fill_ratio"] for r in body]
    summary = {
        "pages": len(rows), "body_pages": len(body),
        "problems": {k: [r["p"] for r in rows if k in r["problems"]]
                     for k in ("越纸", "压页码", "脚注压页码", "正文撞脚注", "元素重叠",
                               "居中块偏心", "标题前错推")},
        "overlap_worst": [(r["p"], r["overlaps"][0]) for r in
                          sorted([r for r in rows if r.get("ovN")],
                                 key=lambda x: -x["ovN"])[:12]],
        "fill_quantiles": [round(st.quantiles(fills, n=21)[i], 3) for i in (0, 2, 5, 10, 15, 18, 19)],
        "font_size_combos": {",".join(k): v for k, v in
                             __import__("collections").Counter(
                                 tuple(r["cellFontSizes"]) for r in body).most_common()},
    }
    OUT.write_text(json.dumps({"rule_snapshot": {"frame_top_px": top, "pageno_top_px": pn_top},
                               "summary": summary, "pages": rows}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
