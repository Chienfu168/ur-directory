"""依產業類型抓取並寫入 data/sources/<產業>.json 快照。"""
from __future__ import annotations

import logging
from datetime import date

from .. import config as C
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


def collect(cfg: dict, only: list[str] | None = None, broad: bool = False,
            client: HttpClient | None = None, gcis: Gcis | None = None, today: str | None = None) -> dict:
    """完整抓取。單一產業失敗不影響其他產業；回傳 {產業: 筆數或錯誤}。"""
    today = today or date.today().isoformat()
    client = client or HttpClient()
    gcis = gcis or Gcis(cfg, HttpClient(throttle=float(cfg["gcis"].get("throttle_seconds", 0.3))))
    result = {}
    for key, ind in C.enabled_industries(cfg, only).items():
        log.info("== %s（%s）", key, ind.get("label"))
        try:
            t = ind["type"]
            if t == "roster":
                body = collect_roster(ind, client)
                n = len(body["records"])
            elif t == "ur_cases":
                body = collect_ur_cases(ind, client, gcis, C.read_json(snapshot_path(key), {}))
                n = len(body["cases"])
            elif t == "gcis_company":
                body = collect_companies(ind, gcis, broad=broad)
                n = len(body["companies"])
            else:
                raise ValueError(f"不認得的產業類型：{t}")
            _save(key, ind, body, today)
            result[key] = n
        except Exception as e:
            log.error("%s 抓取失敗：%s", key, e)
            result[key] = f"失敗：{e}"
    return result


def weekly(cfg: dict, days: int = 7, gcis: Gcis | None = None, today: str | None = None) -> dict:
    """每週：只更新商工登記有異動的公司。"""
    today = today or date.today().isoformat()
    gcis = gcis or Gcis(cfg, HttpClient(throttle=float(cfg["gcis"].get("throttle_seconds", 0.3))))
    result = {}
    for key, ind in C.enabled_industries(cfg).items():
        if ind["type"] != "gcis_company":
            continue
        prev = C.read_json(snapshot_path(key), {})
        body, summary = weekly_companies(ind, gcis, prev, days)
        _save(key, ind, body, today)
        result[key] = summary
    return result
