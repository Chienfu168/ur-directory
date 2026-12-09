"""內政部「民間都更事業」核定案件 → 案件＋實施者。"""
from __future__ import annotations

import csv
import io
import logging
import re

from ..gcis import company_record
from ..http import decode_bytes
from ..normalize import case_id, clean, norm_city, roc_to_iso, to_number

log = logging.getLogger(__name__)

_SPLIT = re.compile(r"[、，,／/；;]")


_NOTE = re.compile(r"[(（][^()（）]*[)）]?$")


def clean_implementer(name: str | None) -> str | None:
    """去掉名稱後的備註：「甲建設股份有限公司(變更)」「乙公司(前期)」「丙公司(力麒建設」。"""
    s = clean(name)
    while s:
        t = clean(_NOTE.sub("", s))
        if not t or t == s:
            break
        s = t
    return s


def split_implementers(text: str | None) -> list[str]:
    """一案多個實施者時拆開（「甲公司、乙公司」），並去掉備註。"""
    if not text:
        return []
    out = []
    for x in _SPLIT.split(text):
        n = clean_implementer(x)
        if n and n not in out:
            out.append(n)
    return out


def parse_cases(data: bytes, src: dict) -> list[dict]:
    text = decode_bytes(data, src.get("encoding"))
    reader = csv.DictReader(io.StringIO(text))
    reader.fieldnames = [(f or "").strip() for f in (reader.fieldnames or [])]
    c = src["columns"]
    missing = [v for v in c.values() if v not in reader.fieldnames]
    if missing:
        raise ValueError(f"{src['name']} 欄位對不上：缺 {missing}，實際欄位 {reader.fieldnames}")
    out = []
    for row in reader:
        name = clean(row.get(c["name"]))
        if not name:
            continue
        approved = roc_to_iso(row.get(c["approved_date"]))
        out.append({
            "id": case_id(name, approved),
            "name": name,
            "city": norm_city(row.get(c["city"])),
            "district": clean(row.get(c["district"])),
            "method": clean(row.get(c["method"])),
            "case_type": clean(row.get(c["case_type"])),
            "area_m2": to_number(row.get(c["area_m2"])),
            "implementers": split_implementers(row.get(c["implementer"])),
            "approved_date": approved,
        })
    out.sort(key=lambda r: (r["approved_date"] or "", r["id"]), reverse=True)
    return out


def collect_ur_cases(ind: dict, client, gcis=None, previous: dict | None = None) -> dict:
    src = ind["source"]
    log.info("下載 %s", src["name"])
    cases = parse_cases(client.get_bytes(src["url"]), src)
    log.info("  %d 案", len(cases))
    names = sorted({n for c in cases for n in c["implementers"]})
    resolved: dict[str, dict | None] = {}
    old = (previous or {}).get("implementers", {})
    if ind.get("resolve_companies") and gcis is not None:
        log.info("比對 %d 個實施者名稱的統編", len(names))
        for i, n in enumerate(names, 1):
            if not _looks_like_company(n):
                resolved[n] = None
                continue
            try:
                row = gcis.find_exact(n)
                resolved[n] = company_record(row) if row else None
            except Exception as e:  # 單筆失敗沿用上次結果
                log.warning("比對 %s 失敗：%s", n, e)
                resolved[n] = old.get(n)
            if i % 100 == 0:
                log.info("  %d/%d", i, len(names))
    else:
        resolved = {n: old.get(n) for n in names}
    source = {k: src.get(k) for k in ("name", "provider", "dataset", "url")} | {"count": len(cases)}
    return {"sources": [source], "cases": cases, "implementers": resolved}


def _looks_like_company(name: str) -> bool:
    return "公司" in name and "更新會" not in name
