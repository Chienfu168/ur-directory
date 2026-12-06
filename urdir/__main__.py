"""都更產業名錄 命令列工具

  python -m urdir collect [--only id,id] [--broad] [--refresh]   完整重抓（寫入 data/sources/）
  python -m urdir weekly  [--since YYYY-MM-DD] [--days 7]         公司異動增量更新
  python -m urdir merge   [--allow-mass-removal]                  合併成 data/entities.jsonl 等
  python -m urdir validate                                        JSON Schema 檢查
  python -m urdir build-site [--base-url URL]                     產出 site/（GitHub Pages）
  python -m urdir check                                           測試能否連到各資料來源
  python -m urdir list-datasets [--only id]                       列出名冊類會抓哪些資料集
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date

from . import common as C


def _only(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()] or None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="urdir", description="都更產業名錄")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("collect", help="完整重抓")
    p.add_argument("--only", help="只跑這些產業 id，逗號分隔")
    p.add_argument("--broad", action="store_true", help="公司類加掃廣義關鍵字（耗時數小時）")
    p.add_argument("--refresh", action="store_true", help="忽略快取")
    p = sub.add_parser("weekly", help="公司異動增量更新")
    p.add_argument("--since", type=date.fromisoformat)
    p.add_argument("--until", type=date.fromisoformat)
    p.add_argument("--days", type=int, default=7)
    p = sub.add_parser("merge", help="合併來源檔")
    p.add_argument("--allow-mass-removal", action="store_true")
    p.add_argument("--max-removal-ratio", type=float, default=0.2)
    sub.add_parser("validate", help="JSON Schema 檢查")
    p = sub.add_parser("build-site", help="產出靜態 API")
    p.add_argument("--base-url", default="")
    sub.add_parser("check", help="測試資料來源連線")
    p = sub.add_parser("list-datasets", help="列出名冊資料集")
    p.add_argument("--only")
    a = ap.parse_args(argv)

    if a.cmd == "collect":
        from .pipeline import collect
        C.REFRESH = a.refresh
        print(json.dumps(collect(_only(a.only), a.broad), ensure_ascii=False, indent=2))
    elif a.cmd == "weekly":
        from .pipeline import weekly
        print(json.dumps(weekly(a.since, a.until, a.days), ensure_ascii=False, indent=2))
    elif a.cmd == "merge":
        from .merge import merge
        print(json.dumps(merge(a.max_removal_ratio, a.allow_mass_removal), ensure_ascii=False, indent=2))
    elif a.cmd == "validate":
        from .validate import validate
        errs = validate()
        for e in errs:
            print(e)
        if errs:
            sys.exit(f"檢查失敗：{len(errs)} 個問題（最多顯示 20 個）")
        print("OK")
    elif a.cmd == "build-site":
        from .site import build
        print(json.dumps(build(a.base_url), ensure_ascii=False, indent=2))
    elif a.cmd == "check":
        sys.exit(check())
    elif a.cmd == "list-datasets":
        from .pipeline import enabled_industries, load_config
        from .sources import opendata
        cat = opendata.load_catalog()
        for ind in enabled_industries(load_config(), _only(a.only)):
            if ind["type"] in ("opendata", "cases"):
                print(f"■ {ind['id']} {ind['name']}")
                for did in opendata.discover(ind, cat):
                    print(f"   {did} {cat.get(did, '(不在清單中)')}")


def check() -> int:
    """逐一測試資料來源主機；任何一個失敗就回傳 1"""
    from .pipeline import enabled_industries, load_config
    from .sources import gcis, opendata
    targets = [
        ("商工登記 API", lambda: gcis.get(gcis.KEYWORD, "Company_Name like 都市更新 and Company_Status eq 01", 0, 1)),
        ("政府資料開放平臺 API", lambda: opendata.dataset_meta("8201")),
    ]
    C.REFRESH = True
    hosts = {}
    for ind in enabled_industries(load_config()):
        for did in [str(i) for i in ind.get("dataset_ids", [])]:
            try:
                for d in opendata.dataset_meta(did).get("distribution") or []:
                    u = d.get("resourceDownloadUrl") or ""
                    host = u.split("/")[2] if "://" in u else u
                    hosts.setdefault(host, (did, u))
            except Exception as e:  # noqa: BLE001
                hosts.setdefault(f"(dataset {did} 資訊)", (did, str(e)))
    for host, (did, u) in hosts.items():
        if u.startswith("http"):
            targets.append((f"{host}（資料集 {did}）", lambda u=u: C.http_get(u, tries=2, timeout=60)))
    bad = 0
    for name, fn in targets:
        try:
            fn()
            print(f"  OK    {name}")
        except Exception as e:  # noqa: BLE001
            bad += 1
            print(f"  FAIL  {name}：{type(e).__name__} {str(e)[:120]}")
    print(f"\n{len(targets) - bad}/{len(targets)} 個來源可連線")
    return 1 if bad else 0


if __name__ == "__main__":
    main()
