"""官方開業名冊（地政士、估價師、建築師…）：CSV 下載 → 人員紀錄。"""
from __future__ import annotations

import csv
import io
import logging
import re

from ..http import decode_bytes
from ..normalize import clean, roc_to_iso, split_city

log = logging.getLogger(__name__)

FIELDS = ("person", "license_no", "valid_until", "office", "address", "phone", "fax", "guild", "tax_id")


def _pick(row: dict, spec) -> str | None:
    if spec is None:
        return None
    if isinstance(spec, list):
        parts = [clean(row.get(s)) for s in spec]
        return clean("".join(p for p in parts if p))
    return clean(row.get(spec))


def parse_roster(data: bytes, src: dict) -> list[dict]:
    text = decode_bytes(data, src.get("encoding"))
    reader = csv.DictReader(io.StringIO(text))
    reader.fieldnames = [(f or "").strip() for f in (reader.fieldnames or [])]
    cols = src["columns"]
    missing = [v for v in cols.values() for v in (v if isinstance(v, list) else [v]) if v not in reader.fieldnames]
    if missing:
        raise ValueError(f"{src['name']} 欄位對不上：缺 {missing}，實際欄位 {reader.fieldnames}")
    out = []
    for row in reader:
        rec = {f: _pick(row, cols.get(f)) for f in FIELDS}
        if not (rec["person"] or rec["office"]):
            continue
        city, district, address = split_city(rec["address"], src.get("default_city"))
        rec.update(city=city, district=district, address=address)
        rec["valid_until"] = roc_to_iso(rec["valid_until"]) or rec["valid_until"]
        if rec["phone"]:
            rec["phone"] = clean(rec["phone"].replace("  ", " "))
        if "tax_id" in cols:  # 有統編才能併到同一家公司；沒設這欄的名冊不加，快照維持原樣
            tax = re.sub(r"\D", "", rec["tax_id"] or "")
            rec["tax_id"] = tax if len(tax) == 8 else None
        else:
            del rec["tax_id"]
        rec["source"] = src["name"]
        out.append(rec)
    return out


def collect_roster(ind: dict, client) -> dict:
    records, used = [], []
    for src in ind["sources"]:
        if src.get("enabled", True) is False:
            continue
        log.info("下載 %s", src["name"])
        meta = {k: src.get(k) for k in ("name", "provider", "dataset", "url")}
        try:
            rows = parse_roster(client.get_bytes(src["url"]), src)
        except Exception as e:  # 單一來源失敗：記下來，由 guard 決定沿用上次資料
            log.error("  %s 失敗：%s", src["name"], e)
            used.append(meta | {"count": 0, "error": str(e)})
            continue
        log.info("  %d 筆", len(rows))
        records.extend(rows)
        used.append(meta | {"count": len(rows)})
    if used and all(u.get("error") for u in used):
        raise RuntimeError("所有來源都失敗：" + "；".join(u["error"] for u in used))
    records.sort(key=lambda r: (r["source"], r["office"] or "", r["person"] or "", r["license_no"] or ""))
    return {"sources": used, "records": records}
