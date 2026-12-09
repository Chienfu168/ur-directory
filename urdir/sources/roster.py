"""官方開業名冊（地政士、估價師、建築師、經紀業…）：CSV 下載 → 人員／事務所紀錄。

來源設定：format（csv／xlsx／json）、columns（含 extra 產業特有欄位）、filters（只保留符合的列）、map（值轉換）。
見 docs/新增產業.md。"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
from datetime import date, datetime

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
    """filters 全部成立才保留。每條：{column, in: [...]} / {column, not_in: [...]} / {column, not_empty: true}
    / {column, regex: "^4100"}（re.search，部分符合即可）。"""
    for f in filters:
        v = clean(row.get(f["column"])) or ""
        if "in" in f and v not in [str(x) for x in f["in"]]:
            return False
        if "not_in" in f and v in [str(x) for x in f["not_in"]]:
            return False
        if f.get("not_empty") and not v:
            return False
        if "regex" in f and not re.search(f["regex"], v):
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


def _cell(v) -> str:
    """Excel 儲存格 → 字串：整數型的小數去掉 .0、日期轉 YYYY-MM-DD、空值成空字串。"""
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _flatten(obj: dict, prefix: str = "") -> dict:
    """JSON 物件攤平：巢狀用「.」接鍵名（{"a": {"b": 1}} → {"a.b": "1"}），陣列用「、」接。"""
    out = {}
    for k, v in obj.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out |= _flatten(v, key + ".")
        elif isinstance(v, list):
            out[key] = "、".join(_cell(x) for x in v if x not in (None, ""))
        else:
            out[key] = _cell(v)
    return out


def _dig(obj, path: str | None):
    for part in (path or "").split("."):
        if part:
            obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def read_rows(data: bytes, src: dict) -> tuple[list[str], list[dict]]:
    """依來源格式（format: csv／xlsx／json，預設 csv）讀成（欄名, 各列 dict）。"""
    fmt = src.get("format", "csv")
    if fmt == "csv":
        reader = csv.DictReader(io.StringIO(decode_bytes(data, src.get("encoding"))))
        names = [(f or "").strip() for f in (reader.fieldnames or [])]
        reader.fieldnames = names
        return names, list(reader)
    if fmt == "xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheet = src.get("sheet", 0)
        ws = wb[sheet] if isinstance(sheet, str) else wb.worksheets[sheet]
        it = ws.iter_rows(min_row=int(src.get("header_row", 1)), values_only=True)
        names = [_cell(v).strip() for v in next(it, [])]
        rows = []
        for vals in it:
            vals = [_cell(v) for v in vals]
            if any(v.strip() for v in vals):
                rows.append({n: v for n, v in zip(names, vals) if n})
        wb.close()
        return [n for n in names if n], rows
    if fmt == "json":
        recs = _dig(json.loads(decode_bytes(data, src.get("encoding"))), src.get("records_path"))
        if not isinstance(recs, list):
            raise ValueError(f"{src['name']}：records_path 指到的不是陣列")
        rows = [_flatten(r) for r in recs if isinstance(r, dict)]
        return list(dict.fromkeys(k for r in rows for k in r)), rows
    raise ValueError(f"{src['name']}：不認得的 format {fmt}")


def fetch_rows(src: dict, client) -> tuple[list[str], list[dict]]:
    """下載並讀列。JSON 來源可設 paging 逐頁抓，直到某頁沒資料（或不足一頁）。"""
    paging = src.get("paging")
    if not paging:
        return read_rows(client.get_bytes(src["url"], src.get("params")), src)
    names, rows = [], []
    size, step = paging.get("size"), int(paging.get("step", 1))
    value = int(paging.get("start", 1))
    for _ in range(int(paging.get("max_pages", 200))):
        params = dict(src.get("params") or {}) | {paging["param"]: value}
        if paging.get("size_param") and size:
            params[paging["size_param"]] = size
        n, page = read_rows(client.get_bytes(src["url"], params), src)
        names += [x for x in n if x not in names]
        rows += page
        if not page or (size and len(page) < int(size)):
            return names, rows
        value += step
    raise ValueError(f"{src['name']}：超過 max_pages {paging.get('max_pages', 200)} 頁還沒抓完，請調高上限")


def parse_roster(data: bytes, src: dict) -> list[dict]:
    return parse_rows(*read_rows(data, src), src)


def parse_rows(fieldnames: list[str], rows: list[dict], src: dict) -> list[dict]:
    cols = dict(src["columns"])
    extra = cols.pop("extra", None) or {}
    filters = src.get("filters") or []
    maps = src.get("map") or {}
    used = [n for spec in list(cols.values()) + list(extra.values()) for n in _names(spec)]
    used += [f["column"] for f in filters] + list(maps)
    missing = [n for n in dict.fromkeys(used) if n not in fieldnames]
    if missing:
        raise ValueError(f"{src['name']} 欄位對不上：缺 {missing}，實際欄位 {fieldnames}")
    out, dropped = [], 0
    for row in rows:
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


LOST = "?\ufffd"  # 原始檔遺失罕用字時常見的替代字元：半形問號、Unicode 替代字元


def repair_names(records: list[dict], gcis) -> tuple[int, list[str]]:
    """名稱含遺失字元、且有統編的紀錄：查商工登記補回名稱。

    只有登記名稱「把遺失字元當任一字」時完全對得上才換（例「?丞廣告股份有限公司」→「滙丞廣告股份有限公司」），
    名稱已改過、查不到或查詢失敗就保留原樣。回傳（補正筆數, 沒補到的名稱）。"""
    fixed, missed, cache = 0, [], {}
    for r in records:
        name = r.get("office") or ""
        if not any(c in name for c in LOST):
            continue
        tax = r.get("tax_id")
        if not tax:
            missed.append(name)
            continue
        if tax not in cache:
            try:
                cache[tax] = gcis.registered_name(tax)
            except Exception as e:  # 查詢失敗不影響整個來源
                log.warning("  查 %s（%s）登記名稱失敗：%s", name, tax, e)
                cache[tax] = None
        real = cache[tax]
        pattern = "".join("." if c in LOST else re.escape(c) for c in name)
        if real and re.fullmatch(pattern, real):
            r["office"] = real
            fixed += 1
        else:
            missed.append(name)
    return fixed, missed


def collect_roster(ind: dict, client, gcis=None) -> dict:
    records, used = [], []
    for src in ind["sources"]:
        if src.get("enabled", True) is False:
            continue
        log.info("下載 %s", src["name"])
        meta = {k: src.get(k) for k in ("name", "provider", "dataset", "url")}
        try:
            rows = parse_rows(*fetch_rows(src, client), src)
        except Exception as e:  # 單一來源失敗：記下來，由 guard 決定沿用上次資料
            log.error("  %s 失敗：%s", src["name"], e)
            used.append(meta | {"count": 0, "error": str(e)})
            continue
        log.info("  %d 筆", len(rows))
        if src.get("repair_names") and gcis is not None:
            fixed, missed = repair_names(rows, gcis)
            log.info("  名稱補正 %d 筆，沒補到 %d 筆", fixed, len(missed))
            meta |= {"names_repaired": fixed, "names_unrepaired": sorted(set(missed))}
        records.extend(rows)
        used.append(meta | {"count": len(rows)})
    if used and all(u.get("error") for u in used):
        raise RuntimeError("所有來源都失敗：" + "；".join(u["error"] for u in used))
    records.sort(key=lambda r: (r["source"], r["office"] or "", r["person"] or "", r["license_no"] or ""))
    return {"sources": used, "records": records}
