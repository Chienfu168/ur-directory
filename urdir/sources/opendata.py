"""來源：政府資料開放平臺 data.gov.tw（各縣市名冊、內政部全國資料）"""
from __future__ import annotations

import csv
import io
import json
import re

from .. import common as C
from ..ids import professional_id

DATASET_API = "https://data.gov.tw/api/v2/rest/dataset/{}"
CATALOG = "https://data.gov.tw/datasets/export/csv"


def load_catalog() -> dict[str, str]:
    """全平臺資料集清單 {編號: 名稱}（快取 7 天）"""
    f = C.cached("dgt_catalog.csv", 7)
    if not f:
        C.log("  下載政府資料開放平臺資料集清單…")
        r = C.http_get(CATALOG, timeout=300)
        f = C.cache_path("dgt_catalog.csv")
        f.write_bytes(r.content)
    rows = csv.DictReader(io.StringIO(f.read_bytes().decode("utf-8-sig", errors="replace")))
    return {r.get("資料集識別碼", ""): r.get("資料集名稱", "") for r in rows}


def discover(ind, catalog: dict[str, str]) -> list[str]:
    ids = {str(i) for i in ind.get("dataset_ids", [])}
    pat, exc = ind.get("catalog_pattern"), ind.get("exclude_pattern")
    if pat and catalog:
        for did, title in catalog.items():
            if re.search(pat, title) and not (exc and re.search(exc, title)):
                ids.add(did)
    skip = {str(i) for i in ind.get("exclude_ids", [])}
    # 設定檔列出的順序優先（排前面的來源在合併時優先），其餘依編號
    listed = [str(i) for i in ind.get("dataset_ids", [])]
    rest = sorted(ids - set(listed), key=lambda x: int(x) if x.isdigit() else 0)
    return [i for i in listed + rest if i not in skip]


def dataset_meta(did: str) -> dict:
    name = f"dgt_meta_{did}.json"
    f = C.cached(name, 7)
    if f:
        return json.loads(f.read_text("utf-8"))
    meta = C.http_get(DATASET_API.format(did)).json().get("result") or {}
    C.cache_path(name).write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
    return meta


def decode(raw: bytes, declared: str | None) -> str:
    encs = []
    if declared:
        encs.append({"BIG5": "cp950", "UTF-8": "utf-8-sig"}.get(declared.upper(), declared))
    encs += ["utf-8-sig", "cp950", "big5hkscs", "utf-16"]
    for e in encs:
        try:
            return raw.decode(e)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def parse_table(text: str, fmt: str, field_map: dict) -> list[dict]:
    """→ list[dict]；CSV 會自動略過表頭前的標題列"""
    names = {n for v in field_map.values() for n in v}
    text = text.replace("﻿", "")
    if fmt == "JSON":
        data = json.loads(text)
        if isinstance(data, dict):
            data = next((v for v in data.values() if isinstance(v, list)), [])
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []
    rows = list(csv.reader(io.StringIO(text)))
    for i, r in enumerate(rows[:20]):
        cells = [c.strip() for c in r]
        if sum(1 for c in cells if c in names) >= 2:
            return [dict(zip(cells, x)) for x in rows[i + 1:] if any(s.strip() for s in x)]
    return []


def pick(row: dict, names) -> str:
    for n in names or []:
        for k, v in row.items():
            if k and k.strip() == n and str(v).strip():
                return str(v).strip()
    return ""


def fetch_dataset(did: str, field_map: dict, catalog: dict | None = None) -> tuple[str, list[dict], str]:
    """下載一個資料集 → (名稱, 資料列, 錯誤訊息)"""
    meta = dataset_meta(did)
    title = meta.get("title") or (catalog or {}).get(did, "")
    dists = sorted(meta.get("distribution") or [],
                   key=lambda d: {"CSV": 0, "JSON": 1}.get((d.get("resourceFormat") or "").upper(), 9))
    dist = next((d for d in dists if (d.get("resourceFormat") or "").upper() in ("CSV", "JSON")), None)
    if not dist:
        return title, [], "沒有 CSV/JSON 可下載"
    fmt = dist["resourceFormat"].upper()
    name = f"dgt_res_{did}.{fmt.lower()}"
    f = C.cached(name, 7)
    if f:
        raw = f.read_bytes()
    else:
        raw = C.http_get(dist["resourceDownloadUrl"], timeout=180).content
        C.cache_path(name).write_bytes(raw)
    table = parse_table(decode(raw, dist.get("resourceCharacterEncoding")), fmt, field_map)
    return title, table, "" if table else "對不到欄位（請在 field_map 補欄位名稱）"


def collect(ind, field_map: dict, catalog: dict) -> tuple[list[dict], list[dict]]:
    """→ (來源紀錄, 資料集報告)"""
    merged: dict[str, dict] = {}
    report = []
    for did in discover(ind, catalog):
        src = f"dgt:{did}"
        try:
            title, table, err = fetch_dataset(did, field_map, catalog)
        except Exception as e:  # noqa: BLE001
            report.append({"industry": ind["id"], "dataset": did, "title": catalog.get(did, ""), "result": f"失敗：{str(e)[:80]}"})
            C.log(f"      {did} 失敗：{str(e)[:80]}")
            continue
        ds_city = C.city_in_text(title)
        n = 0
        for r in table:
            person, office = pick(r, field_map["person"]), pick(r, field_map["office"])
            if not (person or office):
                continue
            lic = pick(r, field_map["license"]) or None
            addr = pick(r, field_map["address"]) or None
            city, dist = C.city_district(addr, ds_city) if addr else (ds_city, "")
            rid = professional_id(ind["id"], lic, person, office)
            fields = {
                "name": C.clean(office) or C.clean(person),
                "address": C.clean(addr),
                "city": city or None,
                "district": dist or None,
                "phone": C.clean(pick(r, field_map.get("phone"))),
                "status": "active",
                "status_text": "開業中（官方名冊）",
            }
            role = {
                "role": ind["id"], "label": ind["name"], "basis": "registry",
                "person": C.clean(person), "license_no": C.clean(lic),
                "license_expiry": C.iso_date(pick(r, field_map.get("expiry"))) or C.clean(pick(r, field_map.get("expiry"))),
                "guild": C.clean(pick(r, field_map.get("guild"))),
                "source": src,
            }
            rec = merged.get(rid)
            if rec is None:
                merged[rid] = {"id": rid, "kind": "professional", "fields": fields, "role": role,
                               "provenance": {k: src for k, v in fields.items() if v},
                               "source": src, "fetched": C.TODAY}
            else:
                # 同一張證出現在多個資料集：空白欄位用後面的來源補
                for k, v in fields.items():
                    if v and not rec["fields"].get(k):
                        rec["fields"][k] = v
                        rec["provenance"][k] = src
                for k, v in role.items():
                    if v and not rec["role"].get(k):
                        rec["role"][k] = v
                if src not in rec["source"]:
                    rec["source"] += f",{src}"
            n += 1
        msg = err or f"{n} 筆"
        report.append({"industry": ind["id"], "dataset": did, "title": title, "result": msg})
        C.log(f"      {did} {title}：{msg}")
        C.pause(2)
    return list(merged.values()), report
