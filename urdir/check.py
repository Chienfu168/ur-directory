"""測試能否連到各資料來源（不寫檔）。"""
from __future__ import annotations

import logging

from . import config as C
from .gcis import Gcis
from .http import HttpClient

log = logging.getLogger(__name__)


def run(cfg: dict) -> list[tuple[str, str, bool, str]]:
    client = HttpClient(retries=2, timeout=60)
    results = []
    gcis = Gcis(cfg, client)
    tests = [
        ("商工登記", "關鍵字查詢", lambda: f"{len(gcis.search_name('都市更新', limit=1000))} 家"),
        ("商工登記", "營業項目（應用三）", lambda: f"{len((gcis.business_items('00113850') or {}).get('items', []))} 項"),
    ]
    for key, ind in C.enabled_industries(cfg).items():
        for src in ind.get("sources") or ([ind["source"]] if ind.get("source", {}).get("url") else []):
            if src.get("enabled", True) is False:
                continue
            tests.append((key, src["name"], lambda u=src["url"]: f"{len(client.get_bytes(u)) // 1024} KB"))
    for group, name, fn in tests:
        try:
            msg = fn()
            ok = True
        except Exception as e:
            ok, msg = False, str(e)[:200]
        results.append((group, name, ok, msg))
        log.info("%s %s / %s：%s", "OK " if ok else "NG ", group, name, msg)
    return results
