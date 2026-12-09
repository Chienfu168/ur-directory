"""依產業類型抓取並寫入 data/sources/<產業>.json 快照。"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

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


WARNINGS = "collect-warnings.md"          # collect（完整抓取）
WEEKLY_WARNINGS = "weekly-warnings.md"    # weekly（商工登記每週異動）；merge 兩個都讀


def write_warnings(today: str, warnings: list[str], name: str = WARNINGS) -> None:
    """抓取警告寫到 .cache/<name>，merge 會放進資料 PR 內文。沒有警告就刪掉舊檔。

    weekly 與 collect 各寫各的檔，同一輪先後執行（每週排程）也不會互相蓋掉。"""
    path = C.CACHE / name
    if not warnings:
        path.unlink(missing_ok=True)
        return
    C.CACHE.mkdir(parents=True, exist_ok=True)
    title = "抓取警告" if name == WARNINGS else "每週異動警告"
    lines = [f"### ⚠ {title}（{today}）", ""] + [f"- {w}" for w in warnings] + ["", ""]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))


def _guard_industry(cfg: dict, key: str, ind: dict, body: dict, prev: dict | None, force: bool) -> None:
    if force:
        return
    reason = G.check(G.snapshot_count(prev), G.snapshot_count(body) or 0, G.settings(cfg, ind))
    if reason:
        raise G.GuardTripped(f"{reason}；保留 {(prev or {}).get('fetched_at')} 的快照（確認無誤可用 --force）")


@dataclass
class Job:
    """一個產業抓取時可用的東西。抓取函式回傳快照內容（dict），筆數由 count 決定。"""
    cfg: dict
    key: str
    ind: dict
    client: HttpClient
    gcis: Gcis
    prev: dict | None
    broad: bool = False
    force: bool = False
    warnings: list[str] = field(default_factory=list)


# 產業類型登記表：type → 抓取函式。新類型寫一個函式加 @register("類型")，不用改 collect()。
# 輸出 {"records": [...]} 的類型（像 roster）會走名冊的合併與移除保護，不用改 merge.py。
COLLECTORS: dict[str, Callable[[Job], dict]] = {}


def register(type_name: str):
    def deco(fn):
        COLLECTORS[type_name] = fn
        return fn
    return deco


@register("roster")
def _roster(job: Job) -> dict:
    body = collect_roster(job.ind, job.client, job.gcis)
    job.warnings += [f"{job.key}／{w}" for w in G.apply_roster(job.cfg, job.ind, body, job.prev, job.force)]
    return body


@register("ur_cases")
def _ur_cases(job: Job) -> dict:
    return collect_ur_cases(job.ind, job.client, job.gcis, job.prev or {})


@register("gcis_company")
def _gcis_company(job: Job) -> dict:
    return collect_companies(job.ind, job.gcis, broad=job.broad)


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
        job = Job(cfg, key, ind, client, gcis, prev, broad, force)
        try:
            fn = COLLECTORS.get(ind["type"])
            if fn is None:
                raise ValueError(f"不認得的產業類型：{ind['type']}（可用：{', '.join(sorted(COLLECTORS))}）")
            body = fn(job)
            _guard_industry(cfg, key, ind, body, prev, force)
            _save(key, ind, body, today)
            result[key] = G.snapshot_count(body) or 0
        except G.GuardTripped as e:
            log.error("%s 觸發移除保護：%s", key, e)
            result[key] = f"保護：{e}"
            warnings.append(f"{key}：{e}")
        except Exception as e:
            log.error("%s 抓取失敗：%s", key, e)
            result[key] = f"失敗：{e}"
            warnings.append(f"{key}：抓取失敗（{e}），沿用上次快照")
        warnings += job.warnings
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
    write_warnings(today, warnings, WEEKLY_WARNINGS)
    return result
