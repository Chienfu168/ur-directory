"""官方開業名冊（地政士、估價師、建築師、經紀業…）：CSV 下載 → 人員／事務所紀錄。

來源設定：columns（含 extra 產業特有欄位）、filters（只保留符合的列）、map（值轉換）。見 docs/新增產業.md。"""
from __future__ import annotations

import csv
import io
import logging
import re

from ..http import decode_bytes
from ..normalize import clean, roc_to_iso, split_city

log = logging.getLogger(__name__)

FIELDS = ("person", "license_no", "valid_until", "office", "address", "phone", "fax", "guild", "tax_id")


def _pick(row: dict, spec, sep: str = "") -> str | None:
    if spec is None:
        return None
    if isinstance(spec, list):
        parts = [clean(row.get(s)) for s in spec]
        return clean(sep.join(p for p in parts if p))
    return clean(row.get(spec))


def _names(spec) -> list[str]:
    return spec if isinstance(spec, list) else [spec]


def _keep(row: dict, filters: list[dict]) -> bool:
    """filters 全部成立才保留。每條：{column, in: [...]} / {column, not_in: [...]} / {column, not_empty: true}。"""
    for f in filters:
        v = clean(row.get(f["column"])) or ""
        if "in" in f and v not in [str(x) for x in f["in"]]:
            return False
        if "not_in" in f and v in [str(x) for x in f["not_in"]]:
            return False
        if f.get("not_empty") and not v:
            return False
    return True


def _remap(row: dict, maps: dict[str, dict]) -> dict:
    """map：{原始欄名: {原值: 新值}}，在取欄位之前換掉；換成空字串＝當作沒有值。沒列到的值不變。"""
    if not maps:
        return row
    row = dict(row)
    for col, m in maps.items():
        v = clean(row.get(col)) or ""
        if v in m:
            row[col] = "" if m[v] is None else str(m[v])
    return row


def parse_roster(data: bytes, src: dict) -> list[dict]:
    text = decode_bytes(data, src.get("encoding"))
    reader = csv.DictReader(io.StringIO(text))
    reader.fieldnames = [(f or "").strip() for f in (reader.fieldnames or [])]
    cols = dict(src["columns"])
    extra = cols.pop("extra", None) or {}
    filters = src.get("filters") or []
    maps = src.get("map") or {}
    used = [n for spec in list(cols.values()) + list(extra.values()) for n in _names(spec)]
    used += [f["column"] for f in filters] + list(maps)
    missing = [n for n in dict.fromkeys(used) if n not in reader.fieldnames]
    if missing:
        raise ValueError(f"{src['name']} 欄位對不上：缺 {missing}，實際欄位 {reader.fieldnames}")
    out, dropped = [], 0
    for row in reader:
        if not _keep(row, filters):
            dropped += 1
            continue
        row = _remap(row, maps)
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
        if extra:  # 產業特有欄位：清單＝多欄用「、」接起來；空值不放。沒設 extra 的名冊不加這個鍵
            rec["extra"] = {k: v for k, spec in extra.items() if (v := _pick(row, spec, "、"))}
        rec["source"] = src["name"]
        out.append(rec)
    if dropped:
        log.info("  %s：依 filters 略過 %d 筆", src["name"], dropped)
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
