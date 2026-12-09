"""命令列：python -m urdir <指令>"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from . import config as C


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="urdir", description="都更產業名錄：抓取、合併、發布")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="測試能否連到各資料來源")
    c = sub.add_parser("collect", help="完整抓取")
    c.add_argument("--only", help="只抓這些產業，逗號分隔（例：land_agent,appraiser）")
    c.add_argument("--broad", action="store_true", help="加掃建設、開發等公司的營業項目（約 4 萬家，耗時數小時）")
    c.add_argument("--force", action="store_true", help="略過移除保護（確認來源真的大量減少時才用）")
    w = sub.add_parser("weekly", help="只更新上週有異動的公司")
    w.add_argument("--days", type=int, default=7)
    w.add_argument("--force", action="store_true", help="略過移除保護")
    d = sub.add_parser("due", help="列出這一輪排程該完整抓取的產業（逗號分隔，可能是空的）")
    d.add_argument("run", choices=["weekly", "monthly"])
    d.add_argument("--date", help="以這天計算（YYYY-MM-DD，預設今天）")
    sub.add_parser("merge", help="合併快照並產出異動清單")
    sub.add_parser("validate", help="JSON Schema 檢查")
    b = sub.add_parser("build-site", help="產出 site/")
    b.add_argument("--out", help="輸出資料夾（預設 site/）")
    a = p.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    cfg = C.load_config()

    if a.cmd == "check":
        from .check import run
        results = run(cfg)
        bad = [r for r in results if not r[2]]
        print(f"\n{len(results) - len(bad)}/{len(results)} 個來源可連線")
        return 1 if bad else 0
    if a.cmd == "collect":
        from .sources import collect
        only = [s.strip() for s in a.only.split(",")] if a.only else None
        res = collect(cfg, only=only, broad=a.broad, force=a.force)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        # 部分失敗或觸發保護：沿用上次快照、照常開 PR（警告寫在 PR 內文）；全部失敗才算錯誤
        return 1 if res and all(isinstance(v, str) for v in res.values()) else 0
    if a.cmd == "weekly":
        from .sources import weekly
        res = weekly(cfg, days=a.days, force=a.force)
        print(json.dumps({k: v if isinstance(v, str) else {x: (len(y) if isinstance(y, list) else y) for x, y in v.items()}
                          for k, v in res.items()},
                         ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "due":
        from datetime import date
        day = date.fromisoformat(a.date) if a.date else date.today()
        print(",".join(C.due_industries(cfg, a.run, day.month)))
        return 0
    if a.cmd == "merge":
        from .merge import run
        s = run(cfg)
        print(f"對象 {s['entities']}（新增 {s['added']}、修改 {s['modified']}、移除 {s['removed']}），案件 {s['cases']}")
        return 0
    if a.cmd == "validate":
        from .validate import run
        errors = run(site=C.SITE)
        for e in errors:
            print(e)
        return 1 if errors else 0
    if a.cmd == "build-site":
        from pathlib import Path
        from .site import build
        build(cfg, Path(a.out) if a.out else None)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
