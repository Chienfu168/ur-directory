"""發布：data/ → site/（GitHub Pages 靜態 API）

site/
  index.html                     說明頁
  v1/index.json                  總覽：筆數、角色、縣市、各檔案網址
  v1/entities.json               全部對象
  v1/by-city/<縣市>.json          依縣市
  v1/by-role/<角色id>.json        依角色
  v1/cases.json                  全部核定案件
  v1/changes/index.json          異動檔清單
  v1/changes/<日期>.json          每次更新的新增／修改／移除
  v1/schemas/*.json              JSON Schema
  downloads/ur-directory.csv     CSV（一列一個對象）
  downloads/ur-directory.xlsx    Excel（總表、各角色、案件）
"""
from __future__ import annotations

import html
import json
import shutil
from urllib.parse import quote

from . import common as C
from .export import write_csv, write_xlsx

API_VERSION = "v1"


def build(base_url: str = "") -> dict:
    entities = C.read_jsonl(C.DATA / "entities.jsonl")
    cases = C.read_jsonl(C.DATA / "cases.jsonl")
    meta_path = C.DATA / "meta.json"
    meta = json.loads(meta_path.read_text("utf-8")) if meta_path.exists() else {}

    if C.SITE.exists():
        shutil.rmtree(C.SITE)
    v = C.SITE / API_VERSION
    v.mkdir(parents=True)

    def url(rel):
        return f"{base_url.rstrip('/')}/{rel}" if base_url else rel

    C.write_json(v / "entities.json", entities, compact=True)
    C.write_json(v / "cases.json", cases, compact=True)

    files = {"entities": url(f"{API_VERSION}/entities.json"), "cases": url(f"{API_VERSION}/cases.json"),
             "by_city": {}, "by_role": {}}
    by_city, by_role = {}, {}
    for e in entities:
        by_city.setdefault(e.get("city") or "未知", []).append(e)
        for r in {r["role"] for r in e["roles"]}:
            by_role.setdefault(r, []).append(e)
    for city, rows in by_city.items():
        C.write_json(v / "by-city" / f"{city}.json", rows, compact=True)
        files["by_city"][city] = url(f"{API_VERSION}/by-city/{quote(city)}.json")
    for role, rows in by_role.items():
        C.write_json(v / "by-role" / f"{role}.json", rows, compact=True)
        files["by_role"][role] = url(f"{API_VERSION}/by-role/{role}.json")

    change_files = sorted((C.DATA / "changes").glob("*.json"))
    (v / "changes").mkdir()
    for f in change_files:
        shutil.copy(f, v / "changes" / f.name)
    C.write_json(v / "changes" / "index.json",
                 [{"date": f.stem, "url": url(f"{API_VERSION}/changes/{f.name}")} for f in reversed(change_files)])
    files["changes"] = url(f"{API_VERSION}/changes/index.json")

    shutil.copytree(C.SCHEMAS, v / "schemas")
    files["schemas"] = {p.stem.replace(".schema", ""): url(f"{API_VERSION}/schemas/{p.name}")
                        for p in sorted(C.SCHEMAS.glob("*.json"))}

    dl = C.SITE / "downloads"
    dl.mkdir()
    write_csv(entities, dl / "ur-directory.csv")
    write_xlsx(entities, cases, meta, dl / "ur-directory.xlsx")
    files["csv"] = url("downloads/ur-directory.csv")
    files["xlsx"] = url("downloads/ur-directory.xlsx")

    index = {
        "api_version": API_VERSION,
        "generated": meta.get("generated", C.TODAY),
        "entity_count": len(entities),
        "case_count": len(cases),
        "roles": meta.get("roles", []),
        "cities": meta.get("cities", []),
        "last_changes": meta.get("last_changes", {}),
        "files": files,
        "license": meta.get("license", ""),
        "source_code": "https://github.com/Chienfu168/ur-directory",
    }
    C.write_json(v / "index.json", index)
    (C.SITE / "index.html").write_text(_landing(index), "utf-8")
    (C.SITE / ".nojekyll").write_text("", "utf-8")
    return {"entities": len(entities), "cases": len(cases), "cities": len(by_city), "roles": len(by_role)}


def _landing(index: dict) -> str:
    roles = "".join(f"<tr><td><code>{html.escape(r['role'])}</code></td><td>{html.escape(r['label'])}</td>"
                    f"<td class=n>{r['count']:,}</td></tr>" for r in index["roles"])
    return f"""<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>都更產業名錄 API</title>
<style>
body{{font:16px/1.6 system-ui,-apple-system,"Noto Sans TC",sans-serif;max-width:760px;margin:40px auto;padding:0 20px;color:#1f2328}}
h1{{font-size:1.6rem;margin-bottom:.2rem}} .sub{{color:#59636e;margin-top:0}}
table{{border-collapse:collapse;width:100%;margin:1rem 0}} td,th{{border-bottom:1px solid #d1d9e0;padding:6px 8px;text-align:left}}
.n{{text-align:right;font-variant-numeric:tabular-nums}} code{{background:#f6f8fa;padding:1px 5px;border-radius:4px}}
a{{color:#0969da}}
</style></head><body>
<h1>都更產業名錄 API</h1>
<p class="sub">更新日期 {html.escape(index['generated'])}｜{index['entity_count']:,} 個對象｜{index['case_count']:,} 件核定案件</p>
<p>以政府開放資料整理的全國都市更新相關業者名錄，提供 App、WordPress 外掛與其他程式使用。</p>
<h2>端點</h2>
<ul>
<li><a href="v1/index.json"><code>v1/index.json</code></a>：總覽與所有檔案網址（使用端從這裡開始）</li>
<li><a href="v1/entities.json"><code>v1/entities.json</code></a>：全部對象</li>
<li><code>v1/by-city/&lt;縣市&gt;.json</code>、<code>v1/by-role/&lt;角色&gt;.json</code>：分檔</li>
<li><a href="v1/cases.json"><code>v1/cases.json</code></a>：核定案件</li>
<li><a href="v1/changes/index.json"><code>v1/changes/index.json</code></a>：異動檔，供增量同步</li>
<li><a href="downloads/ur-directory.xlsx">Excel 下載</a>｜<a href="downloads/ur-directory.csv">CSV 下載</a></li>
</ul>
<h2>角色</h2>
<table><tr><th>代碼</th><th>名稱</th><th class=n>筆數</th></tr>{roles}</table>
<p>{html.escape(index['license'])}</p>
<p><a href="{html.escape(index['source_code'])}">原始碼與資料格式說明</a></p>
</body></html>
"""
