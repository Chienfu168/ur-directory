"""產出 GitHub Pages 靜態 API：site/v1/… 與 site/downloads/…"""
from __future__ import annotations

import csv
import html
import logging
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from . import config as C

log = logging.getLogger(__name__)

API = "v1"
CSV_COLUMNS = [("id", "ID"), ("name", "名稱"), ("roles", "角色"), ("kind", "類型"), ("city", "縣市"),
               ("district", "鄉鎮市區"), ("address", "地址"), ("phone", "電話"), ("fax", "傳真"),
               ("tax_id", "統一編號"), ("representative", "負責人"), ("capital", "資本額"),
               ("ur_items", "都更營業項目"), ("cases_approved", "核定案件數"),
               ("last_approved_date", "最近核定日"), ("people", "人員"), ("updated_at", "更新日")]


def _flat(e: dict, role_labels: dict, items: dict) -> dict:
    co = e.get("company") or {}
    st = e.get("stats") or {}
    return {
        "id": e["id"], "name": e["name"], "kind": e["kind"],
        "roles": "、".join(role_labels.get(r, r) for r in e["roles"]),
        "city": e["city"], "district": e["district"], "address": e["address"],
        "phone": e["phone"], "fax": e["fax"], "tax_id": e["tax_id"],
        "representative": co.get("representative"), "capital": co.get("capital"),
        "ur_items": "、".join(items[i] for i in co.get("business_items", []) if i in items),
        "cases_approved": st.get("cases_approved"), "last_approved_date": st.get("last_approved_date"),
        "people": "、".join(p["name"] for p in e["people"]), "updated_at": e["updated_at"],
    }


def build(cfg: dict, out: Path | None = None, now: datetime | None = None) -> Path:
    out = out or C.SITE
    _clear(out)
    v1 = out / API
    base = cfg["publish"]["base_url"].rstrip("/") + "/"
    now = now or datetime.now(timezone.utc)
    ents = C.read_jsonl(C.DATA / "entities.jsonl")
    cases = C.read_jsonl(C.DATA / "cases.jsonl")
    roles_cfg = cfg["roles"]
    role_labels = {k: v["label"] for k, v in roles_cfg.items()}
    items = {}
    for ind in cfg["industries"].values():
        items.update(ind.get("business_items", {}))

    def url(rel: str) -> str:
        return base + quote(rel)

    def wrap(data, **meta):
        return {"api_version": API, "generated_at": now.isoformat(timespec="seconds"), **meta,
                "count": len(data), "data": data}

    C.write_json(v1 / "entities.json", wrap(ents), pretty=False)
    C.write_json(v1 / "cases.json", wrap(cases), pretty=False)

    by_city, by_role = defaultdict(list), defaultdict(list)
    for e in ents:
        by_city[e["city"] or "未知"].append(e)
        for r in e["roles"]:
            by_role[r].append(e)
    cities = {}
    for city, rows in sorted(by_city.items()):
        rel = f"{API}/by-city/{city}.json"
        C.write_json(out / rel, wrap(rows, city=city), pretty=False)
        cities[city] = {"count": len(rows), "url": url(rel)}
    roles = {}
    for key, rc in roles_cfg.items():
        rows = by_role.get(key)
        if not rows:
            continue
        rel = f"{API}/by-role/{key}.json"
        C.write_json(out / rel, wrap(rows, role=key, label=rc["label"]), pretty=False)
        roles[key] = {"label": rc["label"], "description": rc.get("description"), "count": len(rows), "url": url(rel)}

    # 異動清單
    changes, raw_changes = [], []
    for p in sorted(C.CHANGES.glob("*.json"), reverse=True):
        if p.name == "index.json":
            continue
        ch = C.read_json(p)
        raw_changes.append(ch)
        rel = f"{API}/changes/{p.name}"
        C.write_json(out / rel, ch, pretty=False)
        changes.append({"date": ch["date"], "added": len(ch["added"]), "modified": len(ch["modified"]),
                        "removed": len(ch["removed"]), "url": url(rel)})
    C.write_json(v1 / "changes" / "index.json", {"api_version": API, "changes": changes})

    for p in C.SCHEMAS.glob("*.json"):
        (v1 / "schemas").mkdir(parents=True, exist_ok=True)
        shutil.copy(p, v1 / "schemas" / p.name)

    # 下載檔
    dl = out / "downloads"
    dl.mkdir(parents=True, exist_ok=True)
    flat = [_flat(e, role_labels, items) for e in ents]
    with open(dl / "ur-directory.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow([h for _, h in CSV_COLUMNS])
        for row in flat:
            w.writerow([row.get(k) if row.get(k) is not None else "" for k, _ in CSV_COLUMNS])
    attribution = _attribution(cfg)
    _xlsx(dl / "ur-directory.xlsx", flat, cases, attribution)

    snaps = {}
    for key in C.enabled_industries(cfg):
        s = C.read_json(C.SOURCES / f"{key}.json")
        if s:
            snaps[key] = s.get("fetched_at")
    data_date = max([c["date"] for c in changes] + [d for d in snaps.values() if d] or [now.date().isoformat()])

    if cfg.get("partners"):
        from .partners import write_all
        pindex = write_all(cfg, ents, raw_changes, data_date, dl / "partners", base)
        C.write_json(dl / "partners" / "index.json", pindex)

    from .sync import write_all as write_sync
    write_sync(cfg, ents, data_date, now.isoformat(timespec="seconds"), out, base)

    index = {
        "api_version": API,
        "generated_at": now.isoformat(timespec="seconds"),
        "data_date": data_date,
        "counts": {"entities": len(ents), "cases": len(cases),
                   "kinds": dict(sorted(Counter(e["kind"] for e in ents).items()))},
        "roles": roles,
        "cities": cities,
        "files": {
            "entities": url(f"{API}/entities.json"),
            "cases": url(f"{API}/cases.json"),
            "changes": url(f"{API}/changes/index.json"),
            "sync": url(f"{API}/sync/index.json"),
            "schemas": {p.stem.replace(".schema", ""): url(f"{API}/schemas/{p.name}") for p in sorted(C.SCHEMAS.glob("*.json"))},
            "downloads": {"xlsx": url("downloads/ur-directory.xlsx"), "csv": url("downloads/ur-directory.csv"),
                          "partners": url("downloads/partners/index.json")},
        },
        "changes": changes[:10],
        "sources_fetched_at": snaps,
        "attribution": attribution,
    }
    C.write_json(v1 / "index.json", index)
    (out / ".nojekyll").write_text("", encoding="utf-8")
    _landing(out / "index.html", cfg, index)
    log.info("site/ 已產出：%d 個對象、%d 縣市、%d 角色", len(ents), len(cities), len(roles))
    return out


def _clear(out: Path) -> None:
    """清空輸出資料夾：先刪檔案，資料夾刪不掉就留著（Windows 偶爾被防毒或檔案總管鎖住）。"""
    if not out.exists():
        return
    for p in sorted(out.rglob('*'), key=lambda x: len(x.parts), reverse=True):
        try:
            if p.is_dir():
                p.rmdir()
            else:
                p.unlink()
        except OSError:
            if not p.is_dir():
                raise


def _attribution(cfg: dict) -> dict:
    seen, providers = set(), []
    for ind in cfg["industries"].values():
        if not ind.get("enabled", True):
            continue
        for s in ind.get("sources") or [ind.get("source")]:
            if not s or s.get("enabled", True) is False or s["name"] in seen:
                continue
            seen.add(s["name"])
            providers.append({"name": s["name"], "provider": s.get("provider"), "dataset": s.get("dataset")})
    return {"license": "政府資料開放授權條款-第1版", "license_url": "https://data.gov.tw/license",
            "notice": "資料來自各提供機關之開放資料，轉載請註明來源與擷取日期。", "sources": providers}


def _xlsx(path: Path, flat: list[dict], cases: list[dict], attribution: dict) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "名錄"
    ws.append([h for _, h in CSV_COLUMNS])
    for row in flat:
        ws.append([row.get(k) for k, _ in CSV_COLUMNS])
    ws2 = wb.create_sheet("核定案件")
    cols = [("approved_date", "核定日"), ("city", "縣市"), ("district", "鄉鎮市區"), ("name", "案名"),
            ("method", "處理方式"), ("case_type", "案件類型"), ("area_m2", "更新單元面積(㎡)"), ("implementers", "實施者")]
    ws2.append([h for _, h in cols])
    for c in cases:
        ws2.append(["、".join(c[k]) if k == "implementers" else c[k] for k, _ in cols])
    ws3 = wb.create_sheet("資料來源")
    ws3.append(["資料集", "提供機關", "網址"])
    for s in attribution["sources"]:
        ws3.append([s["name"], s["provider"], s["dataset"]])
    ws3.append([])
    ws3.append([attribution["license"], attribution["notice"]])
    for sheet in (ws, ws2, ws3):
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        sheet.freeze_panes = "A2"
    wb.save(path)


def _landing(path: Path, cfg: dict, index: dict) -> None:
    e = html.escape
    roles = "".join(f"<li><a href='{e(v['url'])}'>{e(v['label'])}</a>：{v['count']} 筆</li>" for v in index["roles"].values())
    srcs = "".join(f"<li><a href='{e(s['dataset'] or '')}'>{e(s['name'])}</a>（{e(s['provider'] or '')}）</li>"
                   for s in index["attribution"]["sources"])
    page = f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(cfg['publish']['title'])}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;line-height:1.7}}code{{background:#f3f3f3;padding:.1em .3em}}</style>
</head><body>
<h1>{e(cfg['publish']['title'])}</h1>
<p>資料日期 {e(index['data_date'])}，共 {index['counts']['entities']} 個對象、{index['counts']['cases']} 件核定案件。</p>
<p>程式使用請從 <a href="{e(index['files']['entities'].rsplit('/', 1)[0])}/index.json"><code>v1/index.json</code></a> 開始。
下載：<a href="downloads/ur-directory.xlsx">Excel</a>、<a href="downloads/ur-directory.csv">CSV</a>。</p>
<h2>角色</h2><ul>{roles}</ul>
<h2>資料來源</h2><ul>{srcs}</ul>
<p>{e(index['attribution']['notice'])}授權：<a href="{e(index['attribution']['license_url'])}">{e(index['attribution']['license'])}</a>。
更正或下架請至 <a href="https://github.com/Chienfu168/ur-directory/issues">GitHub Issues</a>。</p>
</body></html>
"""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
