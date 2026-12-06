"""收集：依 config/industries.yaml 從各來源抓資料，寫入 data/sources/<產業id>.jsonl"""
from __future__ import annotations

import json
from datetime import date, timedelta

import yaml

from . import common as C
from .sources import cases as S_cases
from .sources import gcis as S_gcis
from .sources import opendata as S_od

CASES_FILE = "_cases.jsonl"
REPORT_FILE = "_report.json"


def load_config(path=None) -> dict:
    return yaml.safe_load((path or C.CONFIG).read_text("utf-8"))


def enabled_industries(cfg, only=None) -> list[dict]:
    inds = cfg["industries"]
    if only:
        unknown = set(only) - {i["id"] for i in inds}
        if unknown:
            raise SystemExit(f"設定檔裡沒有這些產業 id：{', '.join(sorted(unknown))}")
        return [i for i in inds if i["id"] in only]
    return [i for i in inds if i.get("enabled", True)]


def _save_report(entries: list[dict], industries: list[str]):
    path = C.SOURCES / REPORT_FILE
    old = json.loads(path.read_text("utf-8")) if path.exists() else []
    keep = [e for e in old if e.get("industry") not in industries]
    for e in entries:
        e.setdefault("at", C.TODAY)
    C.write_json(path, keep + entries)


def collect(only=None, broad=False) -> dict:
    """完整重抓指定產業；每個產業的來源檔整份換新"""
    cfg = load_config()
    field_map = cfg["field_map"]
    inds = enabled_industries(cfg, only)
    catalog = {}
    if any(i["type"] in ("opendata", "cases") for i in inds):
        try:
            catalog = S_od.load_catalog()
        except Exception as e:  # noqa: BLE001
            C.log(f"  ! 資料集清單下載失敗（{e}），只用設定檔裡的 dataset_ids")
    items = S_gcis.Items()
    summary, report = {}, []
    for ind in inds:
        C.log(f"\n■ {ind['name']}（{ind['id']} / {ind['type']}）")
        if ind["type"] == "gcis":
            recs = S_gcis.collect(ind, items, broad=broad)
            report.append({"industry": ind["id"], "dataset": "gcis", "title": "商工登記公司關鍵字＋營業項目",
                           "result": f"{len(recs)} 家"})
        elif ind["type"] == "opendata":
            recs, rep = S_od.collect(ind, field_map, catalog)
            report += rep
        elif ind["type"] == "cases":
            recs, cases, rep = S_cases.collect(ind, field_map, catalog, items)
            report += rep
            if cases:
                C.write_jsonl(C.SOURCES / CASES_FILE, cases)
        else:
            C.log(f"  ! 不認得的 type：{ind['type']}，略過")
            continue
        if not recs:
            # 抓不到任何資料時不覆蓋舊檔，避免來源一時故障把整類資料清空
            C.log(f"  ! {ind['id']} 這次 0 筆，保留舊資料不覆蓋")
            summary[ind["id"]] = "0（保留舊資料）"
            continue
        C.write_jsonl(C.SOURCES / f"{ind['id']}.jsonl", recs)
        summary[ind["id"]] = len(recs)
        C.log(f"  → {len(recs)} 筆")
    _save_report(report, [i["id"] for i in inds])
    return summary


def weekly(since: date | None = None, until: date | None = None, days: int = 7) -> dict:
    """增量更新：查期間內有異動的公司，重新判斷 gcis 類產業與實施者的公司資料"""
    cfg = load_config()
    until = until or date.fromisoformat(C.TODAY) - timedelta(days=1)
    since = since or until - timedelta(days=days - 1)
    C.log(f"■ 公司異動 {since} ~ {until}")
    bans = S_gcis.changed_bans(since, until)
    C.log(f"  共 {len(bans)} 家有異動")
    items = S_gcis.Items()
    items.fetch(bans, force=True)
    summary = {"period": f"{since}~{until}", "changed_companies": len(bans)}
    for ind in enabled_industries(cfg):
        path = C.SOURCES / f"{ind['id']}.jsonl"
        if ind["type"] == "gcis":
            recs, st = S_gcis.update_incremental(ind, C.read_jsonl(path), bans, items)
            C.write_jsonl(path, recs)
            summary[ind["id"]] = st
            C.log(f"  {ind['id']}：{st}")
        elif ind["type"] == "cases":
            # 實施者的公司資料（狀態、地址、代表人）跟著更新；實績不變
            recs = C.read_jsonl(path)
            changed = set(bans)
            n = 0
            for r in recs:
                ban = (r.get("fields") or {}).get("ban")
                if ban in changed and items.get(ban):
                    try:
                        b = S_gcis.basic(ban)
                    except Exception:  # noqa: BLE001
                        continue
                    r["fields"] = S_gcis.company_fields(b or {"Business_Accounting_NO": ban}, items.get(ban))
                    r["fetched"] = C.TODAY
                    n += 1
            C.write_jsonl(path, recs)
            summary[ind["id"]] = {"refreshed": n}
    return summary
