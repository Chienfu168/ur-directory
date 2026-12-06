"""匯出 CSV／Excel（給人看、給不寫程式的使用者）"""
from __future__ import annotations

import csv

from . import common as C

COLUMNS = [
    ("名稱", lambda e: e["name"]),
    ("角色", lambda e: "、".join(dict.fromkeys(r["label"] for r in e["roles"]))),
    ("縣市", lambda e: e.get("city")),
    ("行政區", lambda e: e.get("district")),
    ("地址", lambda e: e.get("address")),
    ("電話", lambda e: e.get("phone")),
    ("代表人／持證人", lambda e: e.get("representative") or "、".join(
        dict.fromkeys(r["person"] for r in e["roles"] if r.get("person")))),
    ("核定案件數", lambda e: (e.get("stats") or {}).get("case_count")),
    ("案件縣市分布", lambda e: "、".join(f"{k}{v}" for k, v in ((e.get("stats") or {}).get("case_cities") or {}).items())),
    ("最近核定日", lambda e: (e.get("stats") or {}).get("last_approved")),
    ("統一編號", lambda e: e.get("ban")),
    ("證號", lambda e: "、".join(dict.fromkeys(r["license_no"] for r in e["roles"] if r.get("license_no")))),
    ("公會", lambda e: "、".join(dict.fromkeys(r["guild"] for r in e["roles"] if r.get("guild")))),
    ("細分類", lambda e: "、".join(dict.fromkeys(r["detail"] for r in e["roles"] if r.get("detail")))),
    ("狀態", lambda e: e.get("status_text") or e.get("status")),
    ("資本額", lambda e: e.get("capital")),
    ("實收資本額", lambda e: e.get("paid_in_capital")),
    ("設立日期", lambda e: e.get("established")),
    ("營業項目代碼", lambda e: "、".join(e.get("business_codes") or [])),
    ("資料來源", lambda e: "、".join(e.get("sources") or [])),
    ("更新日期", lambda e: e.get("updated")),
    ("ID", lambda e: e["id"]),
]
CASE_COLUMNS = [("核定日期", "approved"), ("縣市", "city"), ("行政區", "district"), ("案名", "name"),
                ("處理方式", "method"), ("案件類型", "case_type"), ("面積(㎡)", "area_m2"),
                ("實施者", "implementer_name"), ("實施者ID", "implementer_id"), ("ID", "id")]


def _sorted(entities):
    order = {c: i for i, c in enumerate(C.CITIES)}
    return sorted(entities, key=lambda e: (order.get(e.get("city"), 99), e.get("district") or "", e["name"]))


def write_csv(entities, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([c for c, _ in COLUMNS])
        for e in _sorted(entities):
            w.writerow(["" if (v := fn(e)) is None else v for _, fn in COLUMNS])


def write_xlsx(entities, cases, meta, path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()

    def sheet(ws, header, rows):
        ws.append(header)
        for c in ws[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="F3F3F3")
        for r in rows:
            ws.append(r)
        ws.freeze_panes = "B2"
        if ws.max_row > 1:
            ws.auto_filter.ref = ws.dimensions
        for col in ws.columns:
            width = max(len(str(c.value or "")) for c in list(col)[:300])
            ws.column_dimensions[col[0].column_letter].width = min(max(8, width * 1.6), 48)

    def rows_of(es):
        return [["" if (v := fn(e)) is None else v for _, fn in COLUMNS] for e in _sorted(es)]

    ws = wb.active
    ws.title = "總表"
    sheet(ws, [c for c, _ in COLUMNS], rows_of(entities))
    for r in meta.get("roles", []):
        es = [e for e in entities if any(x["role"] == r["role"] for x in e["roles"])]
        if es:
            sheet(wb.create_sheet(r["label"][:28]), [c for c, _ in COLUMNS], rows_of(es))
    if cases:
        sheet(wb.create_sheet("核定案件"), [c for c, _ in CASE_COLUMNS],
              [[c.get(k) for _, k in CASE_COLUMNS] for c in sorted(cases, key=lambda c: c.get("approved") or "", reverse=True)])
    if meta.get("datasets"):
        sheet(wb.create_sheet("資料來源"), ["產業", "資料集", "名稱", "結果", "擷取日期"],
              [[d.get("industry"), d.get("dataset"), d.get("title"), d.get("result"), d.get("at")] for d in meta["datasets"]])
    wb.save(path)
