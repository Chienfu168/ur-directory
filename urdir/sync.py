"""外部系統線上更新用的同步檔：v1/sync/index.json 與 v1/sync/<角色>/<縣市>.json。

設計重點（詳見 docs/外部系統線上更新手冊.md）：
- 依「產業（角色）× 縣市」切片，外部系統只訂閱需要的切片。
- 每個切片有 hash：內容沒變 hash 就不變，外部系統比對 hash 決定要不要下載。
- 每筆有 fingerprint：對象內容（不含 updated_at）＋平台欄位的雜湊，外部系統比對 fingerprint 決定要不要更新那一筆。
- 每筆有 match：給「還沒存名錄ID」的既有資料比對用（統編、正規化名稱＋縣市、證書字號）。
- 每筆有 partner：已轉成 ur-promoter-app 產業名錄欄位的內容（設定 partners 時才有）。
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

import logging

from . import config as C
from .normalize import name_key

log = logging.getLogger(__name__)

SYNC_VERSION = 1
FINGERPRINT_SKIP = {"updated_at"}


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(e: dict, partner: dict | None = None) -> str:
    """內容指紋：對象（不含 updated_at）＋平台欄位；欄位順序不影響。內容沒變指紋就不變。"""
    body = {k: v for k, v in e.items() if k not in FINGERPRINT_SKIP}
    return hashlib.sha1(_canon([body, partner]).encode("utf-8")).hexdigest()[:16]


def match_keys(e: dict) -> dict:
    licenses = sorted({p["license_no"] for p in e.get("people") or [] if p.get("license_no")})
    return {"tax_id": e.get("tax_id"), "name_key": name_key(e["name"]), "city": e.get("city"),
            "license_nos": licenses}


def slice_hash(records: list[dict]) -> str:
    raw = "\n".join(f"{r['id']}:{r['fingerprint']}" for r in sorted(records, key=lambda r: r["id"]))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def write_all(cfg: dict, ents: list[dict], data_date: str, generated_at: str, out: Path, base_url: str) -> dict:
    """寫 v1/sync/ 全部檔案，回傳 index 內容（同時寫入 v1/sync/index.json）。"""
    sync_dir = out / "v1" / "sync"
    partner_rows, rp = {}, {}
    if cfg.get("partners"):
        from .partners import build_rows, role_partner
        rp = role_partner(cfg)
        for r in build_rows(cfg, ents, data_date, date_of=lambda e: e["updated_at"]):
            partner_rows[r["_id"]] = {k: v for k, v in r.items() if not k.startswith("_")}

    slices: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for e in ents:
        partner = partner_rows.get(e["id"])
        rec = {"id": e["id"], "fingerprint": fingerprint(e, partner), "updated_at": e["updated_at"],
               "match": match_keys(e), "entity": e}
        if partner:
            rec["partner"] = partner
        for role in e["roles"]:
            slices[role][e["city"] or "未知"].append(rec)

    industries = []
    for role, rc in cfg["roles"].items():
        by_city = slices.get(role)
        if not by_city:
            continue
        cities = []
        for city, recs in sorted(by_city.items()):
            recs.sort(key=lambda r: r["id"])
            h = slice_hash(recs)
            rel = f"v1/sync/{role}/{city}.json"
            C.write_json(out / rel, {"sync_version": SYNC_VERSION, "role": role, "label": rc["label"],
                                     "city": city, "data_date": data_date, "hash": h,
                                     "count": len(recs), "data": recs}, pretty=False)
            cities.append({"city": city, "count": len(recs), "hash": h, "url": base_url + quote(rel)})
        industries.append({"role": role, "label": rc["label"], "description": rc.get("description"),
                           "count": sum(c["count"] for c in cities),
                           "partner_category": (rp.get(role) or {}).get("category"),
                           "since": str(rc["since"]) if rc.get("since") else None,
                           "deprecated": bool(rc.get("deprecated", False)),
                           "cities": cities})
        if not rp.get(role) and cfg.get("partners"):
            log.warning("角色 %s（%s）沒有設定 partner.category，不會匯出到平台", role, rc["label"])

    index = {
        "sync_version": SYNC_VERSION,
        "generated_at": generated_at,
        "data_date": data_date,
        "fingerprint": "sha1([對象 JSON（鍵排序、不含 updated_at）, partner]) 前 16 碼",
        "match_order": ["id", "tax_id", "license_nos", "name_key+city"],
        "industries": industries,
    }
    C.write_json(sync_dir / "index.json", index)
    return index
