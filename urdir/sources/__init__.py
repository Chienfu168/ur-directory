"""依產業類型抓取並寫入 data/sources/<產業>.json 快照。"""
from __future__ import annotations

import logging
from datetime import date

from .. import config as C
from .. import guard as G
from ..gcis import Gcis
from ..http import HttpClient
from .companies import collect_companies, weekly_companies
from .roster import collect_roster
from .ur_cases import collect_ur_cases

log = logging.getLogger(__name__)


def snapshot_path(key: str):
    return C.SOURCES / f"{key}.json"


def _save(key: str, ind: dict, body: dict, today: str) -> None:
    snap = {"industry": key, "label": ind.get("label"), "type": ind["type"], "fetched_at": today} | body
    C.write_json(snapshot_path(key), snap)


WARNINGS = "collect-warnings.md"


def write_warnings(today: str, warnings: list[str]) -> None:
    """抓取警告寫到 .cache/collect-warnings.md，merge 會放進資料 PR 內文。沒有警告就刪掉舊檔。"""
    path = C.CACHE / WARNINGS
    if not warnings:
        path.unlink(missing_ok=True)
        return
    C.CACHE.mkdir(parents=True, exist_ok=True)
    lines = [f"### ⚠ 抓取警告（{today}）", ""] + [f"- {w}" for w in warnings] + ["", ""]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))


def _guard_industry(cfg: dict, key: str, ind: dict, body: dict, prev: dict | None, force: bool) -> None:
    if force:
        return
    reason = G.check(G.snapshot_count(prev), G.snapshot_count(body) or 0, G.settings(cfg, ind))
    if reason:
        raise G.GuardTripped(f"{reason}；保留 {(prev or {}).get('fetched_at')} 的快照（確認無誤可用 --force）")


def collect(cfg: dict, only: list[str] | None = None, broad: bool = False,
            client: HttpClient | None = None, gcis: Gcis | None = None, today: str | None = None,
            force: bool = False) -> dict:
    """完整抓取。單一產業失敗不影響其他產業；回傳 {產業: 筆數或「失敗：…」「保護：…」}。

    移除保護（urdir/guard.py）：來源筆數變 0 或大幅減少時不覆蓋上次快照。force=True 略過筆數檢查。"""
    today = today or date.today().isoformat()
    warnings: list[str] = []
    client = client or HttpClient()
    gcis = gcis or Gcis(cfg, HttpClient(throttle=float(cfg["gcis"].get("throttle_seconds", 0.3))))
    result = {}
    for key, ind in C.enabled_industries(cfg, only).items():
        log.info("== %s（%s）", key, ind.get("label"))
        prev = C.read_json(snapshot_path(key))
        try:
            t = ind["type"]
            if t == "roster":
                body = collect_roster(ind, client)
                warnings += [f"{key}／{w}" for w in G.apply_roster(cfg, ind, body, prev, force)]
                n = len(body["records"])
            elif t == "ur_cases":
                body = collect_ur_cases(ind, client, gcis, C.read_json(snapshot_path(key), {}))
                n = len(body["cases"])
            elif t == "gcis_company":
                body = collect_companies(ind, gcis, broad=broad)
                n = len(body["companies"])
            else:
                raise ValueError(f"不認得的產業類型：{t}")
            _guard_industry(cfg, key, ind, body, prev, force)
            _save(key, ind, body, today)
            result[key] = n
        except G.GuardTripped as e:
            log.error("%s 觸發移除保護：%s", key, e)
            result[key] = f"保護：{e}"
            warnings.append(f"{key}：{e}")
        except Exception as e:
            log.error("%s 抓取失敗：%s", key, e)
            result[key] = f"失敗：{e}"
            warnings.append(f"{key}：抓取失敗（{e}），沿用上次快照")
    write_warnings(today, warnings)
    return result


def weekly(cfg: dict, days: int = 7, gcis: Gcis | None = None, today: str | None = None,
           force: bool = False) -> dict:
    """每週：只更新商工登記有異動的公司。"""
    today = today or date.today().isoformat()
    gcis = gcis or Gcis(cfg, HttpClient(throttle=float(cfg["gcis"].get("throttle_seconds", 0.3))))
    result, warnings = {}, []
    for key, ind in C.enabled_industries(cfg).items():
        if ind["type"] != "gcis_company":
            continue
        prev = C.read_json(snapshot_path(key), {})
        body, summary = weekly_companies(ind, gcis, prev, days)
        try:
            _guard_industry(cfg, key, ind, body, prev, force)
        except G.GuardTripped as e:
            log.error("%s 觸發移除保護：%s", key, e)
            warnings.append(f"{key}：{e}")
            result[key] = f"保護：{e}"
            continue
        _save(key, ind, body, today)
        result[key] = summary
    write_warnings(today, warnings)
    return result
