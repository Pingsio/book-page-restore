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
 sec.querySelectorAll(".frame > .line,.frame > .toc-row,.frame > .toc-box,.frame > .native-table,.frame > .cov-el,.frame > .cols2,.sidecol-abs").forEach(el=>{
  const r=el.getBoundingClientRect();
  maxB=Math.max(maxB,r.bottom-pr.top);minT=Math.min(minT,r.top-pr.top);
  maxR=Math.max(maxR,r.right-pr.left);
  if(pnr && r.right-pr.left>pnr.left-pr.left && r.left-pr.left<pnr.right-pr.left) maxBpn=Math.max(maxBpn,r.bottom-pr.top);
  if(el.classList.contains("cells"))fs.add(getComputedStyle(el).fontSize);
 });
 const fn=sec.querySelector(".fn-zone");
 // 重叠自检：流内文本 + 图版 + 栏流子栏（锚点/印章为合法扫描位覆盖，排除）
 const els=[];
 sec.querySelectorAll(".frame > .line,.frame > .toc-row,.frame > .toc-box,.frame > .native-table:not(.fig-plate)").forEach(el=>{
   els.push({el,kind:"text",r:el.getBoundingClientRect()});
 });
 sec.querySelectorAll(".frame > .fig-plate").forEach(el=>{
   els.push({el,kind:"image",r:el.getBoundingClientRect()});
 });
 sec.querySelectorAll(".frame > .cols2 > .vcol,.sidecol-abs").forEach(el=>{
   els.push({el,kind:"text",r:el.getBoundingClientRect()});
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
 out.push({p:i+1,H:+(pr.height).toFixed(1),
  top:minT<1e8?+minT.toFixed(1):0,bottom:+maxB.toFixed(1),pnBottom:+maxBpn.toFixed(1),pnX:pnrX,
  fnTop:fn?+(fn.getBoundingClientRect().top-pr.top).toFixed(1):null,
  fnBot:fn?+(fn.getBoundingClientRect().bottom-pr.top).toFixed(1):null,
  pnTop:pnr?+(pnr.top-pr.top).toFixed(1):null,
  contentRight:+maxR.toFixed(1),
  cellFontSizes:[...fs],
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
    rows = []
    for r, s0 in zip(raw, check["pages"]):
        over_paper = max(r["bottom"], r["fnBot"] or 0) > r["H"] + 1
        # 压页码 = 与页码矩形水平重叠的元素越过页码顶（整版图贴在页码旁边不算）
        over_pageno = (r["pnTop"] is not None and pn_top > 0 and r.get("pnBottom", 0) > pn_top + 1)
        fn_over_pageno = r["fnBot"] is not None and pn_top > 0 and r["fnBot"] > pn_top + 1
        fn_overlap = r["fnTop"] is not None and r["fnTop"] < r["bottom"] - 1
        fill = round((r["bottom"] - top) / (pn_top - top), 3) if pn_top > top else 0.0
        rows.append({**r, "class": s0["class"], "tier": s0["tier"],
                     "ocr_lines": s0["ocr_lines"], "ocr_chars": s0["ocr_chars"],
                     "fill_ratio": fill, "gap_to_pageno_px": round(pn_top - r["bottom"], 1),
                     "problems": [k for k, v in [("越纸", over_paper), ("压页码", over_pageno),
                                                 ("脚注压页码", fn_over_pageno), ("正文撞脚注", fn_overlap),
                                                 ("元素重叠", r.get("ovN", 0) > 0)]
                                  if v]})
    body = [r for r in rows if r["class"] == "body"]
    fills = [r["fill_ratio"] for r in body]
    summary = {
        "pages": len(rows), "body_pages": len(body),
        "problems": {k: [r["p"] for r in rows if k in r["problems"]]
                     for k in ("越纸", "压页码", "脚注压页码", "正文撞脚注", "元素重叠")},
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
