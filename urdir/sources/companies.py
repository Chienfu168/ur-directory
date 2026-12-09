"""都更相關公司（商工登記）：名稱關鍵字＋營業項目。"""
from __future__ import annotations

import logging

from .. import config as C
from ..config import read_json, write_json
from ..gcis import Gcis, company_record

log = logging.getLogger(__name__)


def _qualifies(ind: dict, name: str | None, items: list[str]) -> list[str]:
    """回傳符合的條件：'item'（登記都更業）、'name'（名稱含關鍵字）。"""
    why = []
    if set(items) & set(ind["business_items"]):
        why.append("item")
    if name and any(k in name for k in ind["name_keywords"]):
        why.append("name")
    return why


def _enrich(ind: dict, gcis: Gcis, base: dict, items: list[str] | None = None) -> dict | None:
    tax_id = base["tax_id"]
    if items is None:
        info = gcis.business_items(tax_id)
        items = info["items"] if info else []
    why = _qualifies(ind, base.get("name"), items)
    if not why:
        return None
    return base | {"business_items": items, "matched": why}


def collect_companies(ind: dict, gcis: Gcis, broad: bool = False) -> dict:
    companies: dict[str, dict] = {}
    for kw in ind["name_keywords"]:
        rows = gcis.search_name(kw)
        log.info("名稱含「%s」：%d 家", kw, len(rows))
        for row in rows:
            companies.setdefault(row["Business_Accounting_NO"], company_record(row))
    log.info("查 %d 家的營業項目", len(companies))
    out = {}
    for i, (tax_id, base) in enumerate(sorted(companies.items()), 1):
        rec = _enrich(ind, gcis, base)
        if rec:
            out[tax_id] = rec
        if i % 50 == 0:
            log.info("  %d/%d", i, len(companies))
    if broad:
        out.update(_broad_scan(ind, gcis, skip=set(out)))
    return {"sources": [_source(ind, len(out))], "companies": dict(sorted(out.items()))}


def _broad_scan(ind: dict, gcis: Gcis, skip: set[str]) -> dict:
    """掃建設、開發…等名稱的公司，留下登記都更營業項目者。中斷後可續跑（.cache）。"""
    cache_path = C.CACHE / "broad_items.json"
    cache: dict[str, list[str]] = read_json(cache_path, {})
    candidates: dict[str, dict] = {}
    for kw in ind.get("broad_keywords", []):
        rows = gcis.search_name(kw)
        log.info("加掃名稱含「%s」：%d 家", kw, len(rows))
        for row in rows:
            if row["Business_Accounting_NO"] not in skip:
                candidates.setdefault(row["Business_Accounting_NO"], company_record(row))
    log.info("加掃共 %d 家（已快取 %d）", len(candidates), len(cache))
    found = {}
    for i, (tax_id, base) in enumerate(sorted(candidates.items()), 1):
        if tax_id not in cache:
            info = gcis.business_items(tax_id)
            cache[tax_id] = info["items"] if info else []
            if i % 200 == 0:
                write_json(cache_path, cache, pretty=False)
                log.info("  %d/%d", i, len(candidates))
        rec = _enrich(ind, gcis, base, cache[tax_id])
        if rec:
            found[tax_id] = rec
    write_json(cache_path, cache, pretty=False)
    log.info("加掃找到 %d 家登記都更業", len(found))
    return found


def weekly_companies(ind: dict, gcis: Gcis, previous: dict, days: int = 7) -> tuple[dict, dict]:
    """只處理過去 N 天有異動的公司；回傳 (新快照, 摘要)。"""
    companies = dict(previous.get("companies", {}))
    changed = gcis.changed_since(days)
    log.info("過去 %d 天有異動的公司：%d 家", days, len(changed))
    summary = {"checked": len(changed), "added": [], "updated": [], "removed": []}
    for i, tax_id in enumerate(sorted(changed), 1):
        info = gcis.business_items(tax_id)
        items = info["items"] if info else []
        name = (info or {}).get("name") or changed[tax_id]
        active = info is not None and info.get("status") == "核准設立"
        why = _qualifies(ind, name, items) if active else []
        if why:
            row = gcis.detail(tax_id)
            base = company_record(row) if row else {"tax_id": tax_id, "name": name}
            rec = base | {"business_items": items, "matched": why}
            summary["updated" if tax_id in companies else "added"].append(tax_id)
            companies[tax_id] = rec
        elif tax_id in companies:
            summary["removed"].append(tax_id)
            del companies[tax_id]
        if i % 200 == 0:
            log.info("  %d/%d", i, len(changed))
    snap = {"sources": [_source(ind, len(companies))], "companies": dict(sorted(companies.items()))}
    return snap, summary


def _source(ind: dict, count: int) -> dict:
    s = ind["source"]
    return {k: s.get(k) for k in ("name", "provider", "dataset")} | {"url": s.get("dataset"), "count": count}
