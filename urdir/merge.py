"""合併：data/sources/*.jsonl → data/entities.jsonl、data/cases.jsonl、data/meta.json、data/changes/<日期>.json"""
from __future__ import annotations

import json

from . import common as C
from .pipeline import CASES_FILE, REPORT_FILE, enabled_industries, load_config

FIELDS = ["name", "ban", "representative", "address", "city", "district", "phone", "status", "status_text",
          "capital", "paid_in_capital", "established", "business_codes"]
KIND_RANK = {"company": 0, "professional": 1, "association": 2, "government": 3, "committee": 4, "other": 5}
VOLATILE = {"updated", "fetched"}


def _empty(v):
    return v is None or v == "" or v == []


class MassRemoval(SystemExit):
    pass


def merge(max_removal_ratio: float = 0.2, allow_mass_removal: bool = False) -> dict:
    cfg = load_config()
    inds = enabled_industries(cfg)
    entities: dict[str, dict] = {}

    for ind in inds:
        for rec in C.read_jsonl(C.SOURCES / f"{ind['id']}.jsonl"):
            e = entities.get(rec["id"])
            if e is None:
                e = entities[rec["id"]] = {"id": rec["id"], "kind": rec["kind"], "roles": [],
                                           "provenance": {}, "sources": set(), "fetched": rec.get("fetched")}
            if KIND_RANK.get(rec["kind"], 9) < KIND_RANK.get(e["kind"], 9):
                e["kind"] = rec["kind"]
            prov = rec.get("provenance") or {}
            for f in FIELDS:
                v = (rec.get("fields") or {}).get(f)
                if not _empty(v) and _empty(e.get(f)):
                    e[f] = v
                    e["provenance"][f] = prov.get(f) or rec["source"]
            role = {k: v for k, v in (rec.get("role") or {}).items() if v not in (None, "")}
            key = (role.get("role"), role.get("license_no"), role.get("person"))
            if role and key not in {(r.get("role"), r.get("license_no"), r.get("person")) for r in e["roles"]}:
                e["roles"].append(role)
            if rec.get("stats"):
                e["stats"] = rec["stats"]
            e["sources"].update(s for s in rec["source"].split(",") if s)
            if rec.get("fetched") and (not e["fetched"] or rec["fetched"] > e["fetched"]):
                e["fetched"] = rec["fetched"]

    for e in entities.values():
        for f in FIELDS:
            e.setdefault(f, [] if f == "business_codes" else None)
        e["status"] = e["status"] or "unknown"
        e["sources"] = sorted(e["sources"])
        e["name"] = e["name"] or "(未提供名稱)"

    # ---- 與上一版比較：變動才更新 updated，並產出異動清單
    prev = {e["id"]: e for e in C.read_jsonl(C.DATA / "entities.jsonl")}
    added, updated, removed = [], {}, [i for i in prev if i not in entities]
    for eid, e in entities.items():
        body = {k: v for k, v in e.items() if k not in VOLATILE}
        p = prev.get(eid)
        if p is None:
            added.append(eid)
            e["updated"] = C.TODAY
            continue
        pbody = {k: v for k, v in p.items() if k not in VOLATILE}
        if C.content_hash(body) == C.content_hash(pbody):
            e["updated"] = p.get("updated", C.TODAY)
        else:
            e["updated"] = C.TODAY
            updated[eid] = sorted(k for k in set(body) | set(pbody) if body.get(k) != pbody.get(k))

    if prev and len(removed) > max_removal_ratio * len(prev) and not allow_mass_removal:
        raise MassRemoval(
            f"這次會移除 {len(removed)} / {len(prev)} 筆（超過 {max_removal_ratio:.0%}），"
            "可能是來源故障。確認無誤請加 --allow-mass-removal。資料未寫入。")

    # ---- 案件：確認實施者 ID 存在
    cases = C.read_jsonl(C.SOURCES / CASES_FILE)
    for c in cases:
        if c.get("implementer_id") not in entities:
            c["implementer_id"] = None

    C.write_jsonl(C.DATA / "entities.jsonl", entities.values())
    C.write_jsonl(C.DATA / "cases.jsonl", cases)

    changes = {"date": C.TODAY, "added": sorted(added), "updated": dict(sorted(updated.items())),
               "removed": sorted(removed)}
    if added or updated or removed:
        C.write_json(C.DATA / "changes" / f"{C.TODAY}.json", changes)

    # ---- meta
    role_counts, city_counts = {}, {}
    for e in entities.values():
        for r in e["roles"]:
            role_counts[r["role"]] = role_counts.get(r["role"], 0) + 1
        if e.get("city"):
            city_counts[e["city"]] = city_counts.get(e["city"], 0) + 1
    report_path = C.SOURCES / REPORT_FILE
    meta = {
        "generated": C.TODAY,
        "entity_count": len(entities),
        "case_count": len(cases),
        "roles": [{"role": i["id"], "label": i["name"], "type": i["type"], "count": role_counts.get(i["id"], 0)}
                  for i in inds],
        "cities": [{"city": c, "count": city_counts[c]} for c in C.CITIES if c in city_counts],
        "last_changes": {"added": len(added), "updated": len(updated), "removed": len(removed)},
        "datasets": json.loads(report_path.read_text("utf-8")) if report_path.exists() else [],
        "license": "資料來源為政府開放資料，依「政府資料開放授權條款-第1版」釋出；轉載請註明來源與擷取日期。",
    }
    C.write_json(C.DATA / "meta.json", meta)
    return {"entities": len(entities), "cases": len(cases), **meta["last_changes"]}
