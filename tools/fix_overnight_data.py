"""夜间预跑产物路径与索引自愈：只修 scan 相对路径与索引元数据，不改任何 OCR 文本/几何。

可重复执行；后台调度仍在运行时也能安全跑（只处理已落盘的 full_ocr.json）。
"""
from __future__ import annotations

import json
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
EXPOUT = LAB / "exp_overnight"
INDEX = LAB / "analysis" / "overnight_index.json"


def main() -> None:
    fixed_files = fixed_lines = 0
    stats = {}
    for fp in sorted(EXPOUT.glob("O_*/full_ocr.json")):
        rid = fp.parent.name
        doc = json.loads(fp.read_text(encoding="utf-8"))
        changed = False
        for p in doc["pages"]:
            s = p.get("scan")
            if s and not (LAB / s).is_file():
                cand = f"exp_overnight/{rid}/{Path(s).name}"
                if (LAB / cand).is_file():
                    p["scan"] = cand
                    fixed_lines += 1
                    changed = True
        if changed:
            fp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
            fixed_files += 1
        stats[rid] = {
            "lines": sum(p["line_count"] for p in doc["pages"]),
            "chars": sum(p["char_count"] for p in doc["pages"]),
            "pages": len(doc["pages"]),
            "full_ocr": str(fp),
        }

    if INDEX.is_file():
        idx = json.loads(INDEX.read_text(encoding="utf-8"))
        updated = 0
        for rid, v in idx["items"].items():
            if rid in stats:
                s = stats[rid]
                if (v.get("status") != "ok" or v.get("lines") != s["lines"]
                        or v.get("chars") != s["chars"] or v.get("full_ocr") != s["full_ocr"]):
                    v.update({"status": "ok", "lines": s["lines"], "chars": s["chars"],
                              "full_ocr": s["full_ocr"], "mineru_rc": v.get("mineru_rc", 0),
                              "lines_rc": 0, "cleanup_blocked": False})
                    updated += 1
        idx["updated_at"] = __import__("datetime").datetime.now().isoformat(timespec="seconds")
        INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        updated = 0
    print(json.dumps({"full_ocr_files": len(stats), "fixed_files": fixed_files,
                      "fixed_scan_lines": fixed_lines, "index_records_updated": updated},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
