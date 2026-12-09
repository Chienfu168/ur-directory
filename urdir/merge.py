"""合併各產業快照 → data/entities.jsonl、data/cases.jsonl、data/changes/<日期>.json。"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import date

from . import config as C
from .normalize import clean, company_id, office_id, org_id, split_city

log = logging.getLogger(__name__)

ENTITY_FIELDS = ("id", "kind", "name", "roles", "city", "district", "address", "phone", "fax",
                 "tax_id", "company", "people", "stats", "sources", "extra", "updated_at")
# extra：{角色: {欄位: 值}}，產業特有欄位；沒有時整個鍵省略（既有對象的內容與指紋不變）
COMPARE_SKIP = {"updated_at"}


def _blank(eid: str, kind: str, name: str) -> dict:
    return {"id": eid, "kind": kind, "name": name, "roles": [], "city": None, "district": None,
            "address": None, "phone": None, "fax": None, "tax_id": None, "company": None,
            "people": [], "stats": None, "sources": [], "extra": {}, "updated_at": None}


def _add(e: dict, role: str | None = None, source: str | None = None) -> None:
    if role and role not in e["roles"]:
        e["roles"].append(role)
    if source and source not in e["sources"]:
        e["sources"].append(source)


def _apply_company(e: dict, rec: dict) -> None:
    e["tax_id"] = rec["tax_id"]
    e["name"] = rec.get("name") or e["name"]
    city, district, address = split_city(rec.get("address"))
    e.update(city=city, district=district, address=address)
    company = {k: rec.get(k) for k in ("status", "capital", "paid_in_capital", "representative",
                                       "register_org", "setup_date", "last_change_date")}
    if "business_items" in rec:
        company["business_items"] = rec["business_items"]
    elif e["company"] and "business_items" in e["company"]:
        company["business_items"] = e["company"]["business_items"]
    e["company"] = company


def _org_kind(name: str) -> str:
    if "更新會" in name:
        return "association"
    if name.endswith(("政府", "局", "處", "署", "部", "公所")) or "政府" in name:
        return "government"
    return "organization"


def build(cfg: dict, snapshots: dict[str, dict]) -> tuple[dict[str, dict], list[dict]]:
    """純函式：快照 → (對象 dict, 案件 list)。不碰檔案，方便測試。"""
    ents: dict[str, dict] = {}
    inds = cfg["industries"]

    def get(eid, kind, name):
        if eid not in ents:
            ents[eid] = _blank(eid, kind, name)
        return ents[eid]

    # 1. 都更相關公司
    for key, snap in snapshots.items():
        if snap.get("type") != "gcis_company":
            continue
        ind = inds[key]
        for tax_id, rec in snap.get("companies", {}).items():
            e = get(company_id(tax_id), "company", rec.get("name"))
            _apply_company(e, rec)
            if "item" in rec.get("matched", []):
                _add(e, ind["item_role"], key)
            if "name" in rec.get("matched", []):
                _add(e, ind["name_role"], key)

    # 2. 核定案件與實施者
    cases_out: list[dict] = []
    for key, snap in snapshots.items():
        if snap.get("type") != "ur_cases":
            continue
        role = inds[key]["role"]
        resolved = snap.get("implementers", {})
        name_to_id: dict[str, str] = {}
        for name in sorted({n for c in snap["cases"] for n in c["implementers"]}):
            rec = resolved.get(name)
            if rec:
                e = get(company_id(rec["tax_id"]), "company", rec.get("name"))
                if e["company"] is None:
                    _apply_company(e, rec)
            else:
                e = get(org_id(name), _org_kind(name), name)
            _add(e, role, key)
            name_to_id[name] = e["id"]
        per: dict[str, list[dict]] = {}
        for c in snap["cases"]:
            ids = [name_to_id[n] for n in c["implementers"]]
            cases_out.append({k: c[k] for k in ("id", "name", "city", "district", "method", "case_type",
                                                "area_m2", "approved_date")}
                             | {"implementers": c["implementers"], "implementer_ids": ids})
            for i in ids:
                per.setdefault(i, []).append(c)
        for eid, cs in per.items():
            e = ents[eid]
            cities = Counter(c["city"] for c in cs if c["city"])
            dates = [c["approved_date"] for c in cs if c["approved_date"]]
            e["stats"] = {
                "cases_approved": len(cs),
                "case_cities": dict(sorted(cities.items(), key=lambda kv: (-kv[1], kv[0]))),
                "last_approved_date": max(dates) if dates else None,
            }
            if e["city"] is None and cities:
                e["city"] = cities.most_common(1)[0][0]

    # 3. 名冊類（roster 及其他輸出 records 的類型）→ 事務所／公司
    for key, snap in snapshots.items():
        if snap.get("type") in ("gcis_company", "ur_cases") or "records" not in snap:
            continue
        role = inds[key]["role"]
        for r in snap.get("records", []):
            office = r.get("office") or (f"{r['person']}事務所" if r.get("person") else None)
            if not office:
                continue
            if r.get("tax_id"):  # 有統編（如經紀業）：併到同一家公司，跟登記都更業、實施者共用一筆
                e = get(company_id(r["tax_id"]), "company", office)
                e["tax_id"] = e["tax_id"] or r["tax_id"]
            else:
                e = get(office_id(office, r.get("city")), "office", office)
            _add(e, role, key)
            for f in ("city", "district", "address", "phone", "fax"):
                if e[f] is None and r.get(f):
                    e[f] = r[f]
            for k, v in (r.get("extra") or {}).items():  # 同一對象多筆紀錄：先出現的值優先
                e["extra"].setdefault(role, {}).setdefault(k, v)
            if r.get("person"):
                p = {"name": r["person"], "role": role, "license_no": r.get("license_no"),
                     "valid_until": r.get("valid_until")}
                if p not in e["people"]:
                    e["people"].append(p)

    for e in ents.values():
        e["roles"].sort()
        e["sources"].sort()
        e["people"].sort(key=lambda p: (p["role"], p["name"], p["license_no"] or ""))
        e["name"] = clean(e["name"]) or e["id"]
        if e["extra"]:
            e["extra"] = {r: dict(sorted(v.items())) for r, v in sorted(e["extra"].items())}
        else:
            del e["extra"]
    cases_out.sort(key=lambda c: (c["approved_date"] or "", c["id"]), reverse=True)
    return ents, cases_out


def _comparable(e: dict) -> dict:
    return {k: v for k, v in e.items() if k not in COMPARE_SKIP}


def diff(old: dict[str, dict], new: dict[str, dict], today: str) -> dict:
    """比較新舊對象；同時設定 new 的 updated_at（沒變就沿用舊值）。"""
    added, modified, removed = [], [], []
    for eid, e in new.items():
        prev = old.get(eid)
        if prev is None:
            e["updated_at"] = today
            added.append({"id": eid, "name": e["name"], "roles": e["roles"]})
        elif _comparable(prev) != _comparable(e):
            e["updated_at"] = today
            fields = sorted(k for k in ENTITY_FIELDS if k not in COMPARE_SKIP and prev.get(k) != e.get(k))
            modified.append({"id": eid, "name": e["name"], "fields": fields})
        else:
            e["updated_at"] = prev.get("updated_at") or today
    for eid, prev in old.items():
        if eid not in new:
            removed.append({"id": eid, "name": prev.get("name"), "roles": prev.get("roles", [])})
    return {"date": today, "previous_count": len(old), "count": len(new),
            "added": added, "modified": modified, "removed": removed}


def combine_changes(first: dict, second: dict) -> dict:
    """同一天第二次以後的更新：把兩次異動合成「當天第一次更新前 → 最新」的異動。

    - 先新增、後修改 → 仍是新增（名稱、角色用最新的）
    - 先新增、後移除 → 兩邊都不列（當天出現又消失，外部系統不需要知道）
    - 先移除、後又新增 → 列為修改（fields 空白＝整筆更新）
    - 兩次都修改 → 欄位取聯集"""
    added = {x["id"]: x for x in first["added"]}
    modified = {x["id"]: x for x in first["modified"]}
    removed = {x["id"]: x for x in first["removed"]}
    for x in second["added"]:
        if x["id"] in removed:
            del removed[x["id"]]
            # 不知道跟移除前差在哪些欄位：fields 留空，外部系統當整筆更新
            modified[x["id"]] = {"id": x["id"], "name": x["name"], "fields": []}
        else:
            added[x["id"]] = x
    for x in second["modified"]:
        if x["id"] in added:
            added[x["id"]] = added[x["id"]] | {"name": x["name"]}
        else:
            prev = modified.get(x["id"], {"fields": []})
            modified[x["id"]] = x | {"fields": sorted(set(prev["fields"]) | set(x["fields"]))}
    for x in second["removed"]:
        if x["id"] in added:
            del added[x["id"]]
        else:
            modified.pop(x["id"], None)
            removed[x["id"]] = x
    return {"date": first["date"], "previous_count": first["previous_count"], "count": second["count"],
            "added": list(added.values()), "modified": list(modified.values()), "removed": list(removed.values())}


def write_changes_index() -> None:
    """data/changes/index.json：每次異動的筆數摘要（新到舊）。"""
    items = []
    for p in sorted(C.CHANGES.glob("*.json"), reverse=True):
        if p.name == "index.json":
            continue
        ch = C.read_json(p)
        items.append({"date": ch["date"], "added": len(ch["added"]),
                      "modified": len(ch["modified"]), "removed": len(ch["removed"])})
    C.write_json(C.CHANGES / "index.json", {"api_version": "v1", "changes": items})


def load_snapshots(cfg: dict) -> dict[str, dict]:
    snaps = {}
    for key, ind in C.enabled_industries(cfg).items():
        snap = C.read_json(C.SOURCES / f"{key}.json")
        if snap is None:
            log.warning("%s 沒有快照（data/sources/%s.json），略過", key, key)
            continue
        snaps[key] = snap
    return snaps


def run(cfg: dict, today: str | None = None) -> dict:
    today = today or date.today().isoformat()
    snaps = load_snapshots(cfg)
    ents, cases = build(cfg, snaps)
    old = {e["id"]: e for e in C.read_jsonl(C.DATA / "entities.jsonl")}
    ch = diff(old, ents, today)
    rows = [{k: ents[i][k] for k in ENTITY_FIELDS if k in ents[i]} for i in sorted(ents)]
    C.write_jsonl(C.DATA / "entities.jsonl", rows)
    C.write_jsonl(C.DATA / "cases.jsonl", cases)
    changed = bool(ch["added"] or ch["modified"] or ch["removed"])
    if changed:  # 同一天已經更新過：累加，不覆蓋（外部系統可能還沒讀到前一次）
        prev_ch = C.read_json(C.CHANGES / f"{today}.json")
        C.write_json(C.CHANGES / f"{today}.json", combine_changes(prev_ch, ch) if prev_ch else ch)
    write_changes_index()
    roles = Counter(r for e in rows for r in e["roles"])
    summary = {
        "date": today, "changed": changed, "entities": len(rows), "cases": len(cases),
        "added": len(ch["added"]), "modified": len(ch["modified"]), "removed": len(ch["removed"]),
        "roles": dict(sorted(roles.items())),
        "snapshots": {k: {"fetched_at": s.get("fetched_at"), "sources": s.get("sources", [])} for k, s in snaps.items()},
    }
    C.write_json(C.ROOT / "merge.json", summary)
    C.CACHE.mkdir(exist_ok=True)
    warn = "".join((C.CACHE / n).read_text(encoding="utf-8")
                   for n in ("weekly-warnings.md", "collect-warnings.md") if (C.CACHE / n).exists())
    with open(C.CACHE / "merge-summary.md", "w", encoding="utf-8", newline="\n") as f:
        f.write(summary_markdown(cfg, summary, ch, warn))
    return summary


def summary_markdown(cfg: dict, s: dict, ch: dict, warnings: str = "", limit: int = 30) -> str:
    labels = {k: v["label"] for k, v in cfg["roles"].items()}
    lines = [f"## 資料更新 {s['date']}", ""] + ([warnings.rstrip(), ""] if warnings else []) + [
             f"- 對象 {s['entities']} 筆（新增 {s['added']}、修改 {s['modified']}、移除 {s['removed']}）",
             f"- 核定案件 {s['cases']} 件", "", "| 角色 | 筆數 |", "| --- | --- |"]
    lines += [f"| {labels.get(r, r)} | {n} |" for r, n in s["roles"].items()]
    lines += ["", "| 產業 | 抓取日 | 來源筆數 |", "| --- | --- | --- |"]
    for k, v in s["snapshots"].items():
        cnt = "、".join(f"{x['name']} {x.get('count')}" + (f"（⚠ 沿用 {x.get('kept_from')}）" if x.get("guard") else "")
                       for x in v["sources"])
        lines.append(f"| {k} | {v['fetched_at']} | {cnt} |")
    for title, items in (("新增", ch["added"]), ("移除", ch["removed"]), ("修改", ch["modified"])):
        if not items:
            continue
        lines += ["", f"<details><summary>{title} {len(items)} 筆</summary>", ""]
        for it in items[:limit]:
            extra = "、".join(it.get("fields") or [labels.get(r, r) for r in it.get("roles", [])])
            lines.append(f"- `{it['id']}` {it['name']}（{extra}）")
        if len(items) > limit:
            lines.append(f"- …其餘 {len(items) - limit} 筆見 data/changes/{s['date']}.json")
        lines += ["", "</details>"]
    lines += ["", "請檢查移除筆數是否異常（例如來源欄位改版造成整批消失）再合併。", ""]
    return "\n".join(lines)
