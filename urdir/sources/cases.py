"""來源：內政部國土管理署「民間都更事業」等核定案件資料 → 實施者與實績"""
from __future__ import annotations

import re

from .. import common as C
from ..ids import case_id, company_id, org_id
from . import gcis, opendata


def implementer_kind(name: str) -> str:
    if "都市更新會" in name:
        return "association"
    if re.search("有限公司|股份", name):
        return "company"
    if re.search("管理委員會|管委會", name):
        return "committee"
    if re.search("政府|公所|署$|局$|部$|處$|中心$|基金|公司$", name):
        return "government"
    return "other"


def collect(ind, field_map: dict, catalog: dict, items: gcis.Items) -> tuple[list[dict], list[dict], list[dict]]:
    """→ (實施者來源紀錄, 案件, 資料集報告)"""
    cases, report = [], []
    for did in opendata.discover(ind, catalog):
        src = f"dgt:{did}"
        try:
            title, table, err = opendata.fetch_dataset(did, field_map, catalog)
        except Exception as e:  # noqa: BLE001
            report.append({"industry": ind["id"], "dataset": did, "title": catalog.get(did, ""), "result": f"失敗：{str(e)[:80]}"})
            continue
        for r in table:
            imp = C.clean(opendata.pick(r, field_map["implementer"]))
            name = C.clean(opendata.pick(r, field_map["case_name"]))
            if not imp or not name:
                continue
            city = C.norm_tw(opendata.pick(r, field_map.get("case_city", ["縣市"]))) or None
            city = C.LEGACY.get(city, city)
            cases.append({
                "id": case_id(name, city),
                "name": name,
                "method": C.clean(opendata.pick(r, field_map["method"])),
                "city": city,
                "district": C.clean(opendata.pick(r, field_map.get("case_district", ["鄉鎮市區"]))),
                "area_m2": C.to_float(opendata.pick(r, field_map["area"])),
                "case_type": C.clean(opendata.pick(r, field_map["case_type"])),
                "implementer_name": imp,
                "implementer_id": None,
                "approved": C.iso_date(opendata.pick(r, field_map["approved"])),
                "source": src,
            })
        report.append({"industry": ind["id"], "dataset": did, "title": title, "result": err or f"{len(table)} 件"})
        C.log(f"      {did} {title}：{err or f'{len(table)} 件'}")

    # 同一案件重複出現（多個資料集）只留一筆
    cases = list({c["id"]: c for c in cases}.values())

    # 依實施者彙整
    agg: dict[str, dict] = {}
    for c in cases:
        a = agg.setdefault(c["implementer_name"], {"n": 0, "cities": {}, "last": None})
        a["n"] += 1
        if c["city"]:
            a["cities"][c["city"]] = a["cities"].get(c["city"], 0) + 1
        if c["approved"] and (not a["last"] or c["approved"] > a["last"]):
            a["last"] = c["approved"]

    companies = [n for n in agg if implementer_kind(n) == "company"]
    C.log(f"    {len(agg)} 個實施者，其中 {len(companies)} 家公司，查商工登記…")
    found: dict[str, dict] = {}
    for i, name in enumerate(companies, 1):
        try:
            hit = gcis.name_lookup(name)
        except Exception as e:  # noqa: BLE001
            C.log(f"    ! 查 {name} 失敗：{e}")
            hit = None
        if hit:
            found[name] = hit
        if i % 50 == 0:
            C.log(f"      {i}/{len(companies)}")
    items.fetch([h["Business_Accounting_NO"] for h in found.values()])

    records, name_to_id = [], {}
    for name, a in agg.items():
        kind = implementer_kind(name)
        main_city = max(a["cities"], key=a["cities"].get) if a["cities"] else None
        stats = {"case_count": a["n"], "case_cities": dict(sorted(a["cities"].items(), key=lambda x: -x[1])),
                 "last_approved": a["last"]}
        hit = found.get(name)
        if hit:
            fields = gcis.company_fields(hit, items.get(hit["Business_Accounting_NO"]))
            rid = company_id(fields["ban"])
            detail = None if fields["status"] == "active" else f"已非核准設立（{fields.get('status_text') or '狀態不明'}）"
            src = f"{ind['dataset_label']}+gcis" if ind.get("dataset_label") else "cases+gcis"
        else:
            # 都市更新會、公部門、查無同名公司者：以名稱＋主要案件縣市產生 ID
            kind = "other" if kind == "company" else kind
            rid = org_id(kind, name, main_city)
            fields = {"name": name, "city": main_city, "status": "unknown", "status_text": None}
            detail = "商工登記查無同名公司" if implementer_kind(name) == "company" else None
            src = "cases"
        name_to_id[name] = rid
        records.append({
            "id": rid,
            "kind": "company" if hit else kind,
            "fields": fields,
            "role": {"role": ind["id"], "label": ind["name"], "basis": "case", "detail": detail, "source": src},
            "stats": stats,
            "source": src,
            "fetched": C.TODAY,
        })
    for c in cases:
        c["implementer_id"] = name_to_id.get(c["implementer_name"])
    return records, cases, report
