"""產出平台（ur-promoter-app）產業名錄 CSV 匯入檔。

平台的匯入規則（src/inc/partner_import.php）：
- 欄位依第一列標題對應；只有「名稱相同」才算同一個單位。
- 「略過重複」模式：同名的不動；「更新」模式：同名的以檔案中**有填**的欄位覆蓋，空白保留原值。
- 單檔上限 5 MB。

所以產出三種檔：
- full-*.csv     完整欄位，給「略過重複」模式新增單位用。
- update-*.csv   只有事實欄位（地區、電話、核對、來源），給「更新」模式刷新既有單位，
                 不會蓋掉平台上人工寫的標語、簡介、分類、權重。
- changes-<日期>.csv  某次異動：新增的給完整欄位、修改的給事實欄位、移除的標為已下架；用「更新」模式匯入。
"""
from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from pathlib import Path

HEADER = ["名稱", "分類", "地區", "標語", "簡介", "聯絡人", "電話", "Email", "官方網站", "等級", "權重",
          "狀態", "已核對", "核對日", "資料來源", "來源網址", "置頂到期", "排序", "服務標籤", "名錄ID"]
# 名錄ID：平台目前不認得這欄，匯入時會略過並在預覽列出；之後平台可改用它比對，避免同名不同家。
UPDATE_FIELDS = {"名稱", "地區", "電話", "已核對", "核對日", "資料來源", "來源網址", "名錄ID"}
MAX_PEOPLE = 10


def _tai(s: str | None, on: bool) -> str:
    return (s or "").replace("臺", "台") if on else (s or "")


def _source_urls(cfg: dict) -> dict[str, list[dict]]:
    out = {}
    for key, ind in cfg["industries"].items():
        srcs = ind.get("sources") or ([ind["source"]] if ind.get("source") else [])
        out[key] = [s for s in srcs if s.get("enabled", True) is not False]
    return out


def _source_url(e: dict, srcs: dict[str, list[dict]]) -> str:
    for key in e["sources"]:
        cands = srcs.get(key) or []
        for s in cands:
            if s.get("default_city") and s["default_city"] == e["city"]:
                return s.get("dataset") or ""
        if cands:
            return cands[0].get("dataset") or ""
    return ""


def _categories(e: dict, order: dict[str, str]) -> list[str]:
    cats = []
    for role, label in order.items():
        if role in e["roles"] and label not in cats:
            cats.append(label)
    return cats


def _tagline(e: dict, role_labels: dict) -> str:
    st = e.get("stats")
    if st:
        return f"都更實施者・核定 {st['cases_approved']} 案"
    if "ur_registered" in e["roles"]:
        return "登記都市更新重建／整建維護業"
    if "ur_named" in e["roles"]:
        return "都市更新相關公司"
    people = e.get("people") or []
    labels = "、".join(dict.fromkeys(role_labels.get(r, r) for r in e["roles"]))
    if len(people) > 1:
        return f"{labels}・{len(people)} 位執業"
    return f"開業{labels}" if labels else ""


def _description(e: dict, role_labels: dict, data_date: str) -> str:
    lines = []
    co = e.get("company")
    if co:
        bits = [f"統一編號 {e['tax_id']}"] if e.get("tax_id") else []
        if co.get("representative"):
            bits.append(f"代表人 {co['representative']}")
        if co.get("capital"):
            bits.append(f"資本額 {co['capital']:,} 元")
        if bits:
            lines.append("；".join(bits) + "。")
    st = e.get("stats")
    if st:
        cities = "、".join(f"{c} {n}" for c, n in list(st["case_cities"].items())[:5])
        last = f"，最近核定 {st['last_approved_date']}" if st.get("last_approved_date") else ""
        lines.append(f"內政部核定都更事業計畫 {st['cases_approved']} 案（{cities}）{last}。")
    people = e.get("people") or []
    if people:
        names = "、".join(f"{p['name']}（{role_labels.get(p['role'], p['role'])}）" for p in people[:MAX_PEOPLE])
        more = f"等 {len(people)} 位" if len(people) > MAX_PEOPLE else ""
        lines.append(f"執業人員：{names}{more}。")
    if e.get("address"):
        lines.append(f"地址：{e['address']}")
    lines.append(f"資料來源：政府開放資料（擷取 {data_date}）。")
    return "\n".join(lines)


def build_rows(cfg: dict, ents: list[dict], data_date: str, date_of=None) -> list[dict]:
    """對象 → 匯入列（含 _id、_category_key、_city 供分檔用）。名稱重複時加縣市區分。

    date_of(e)：核對日與簡介擷取日改用每筆自己的日期（同步檔用 updated_at，內容沒變就不會變）。"""
    pc = cfg["partners"]
    order = pc["category_by_role"]
    role_labels = {k: v["label"] for k, v in cfg["roles"].items()}
    srcs = _source_urls(cfg)
    tai = pc.get("region_tai", True)
    kinds = set(pc.get("kinds") or ["company", "office"])
    ents = [e for e in ents if e["kind"] in kinds]
    name_count = Counter(e["name"] for e in ents)
    rows = []
    for e in ents:
        cats = _categories(e, order)
        if not cats:
            continue
        name = e["name"]
        if name_count[name] > 1:
            name = f"{name}（{_tai(e['city'] or '未知縣市', tai)}）"
        people = e.get("people") or []
        d = date_of(e) if date_of else data_date
        rows.append({
            "_id": e["id"], "_category": cats[0], "_city": e["city"] or "未知",
            "名稱": name,
            "分類": cats[0],
            "地區": _tai((e["city"] or "") + (e["district"] or ""), tai),
            "標語": _tagline(e, role_labels),
            "簡介": _description(e, role_labels, d),
            "聯絡人": people[0]["name"] if len(people) == 1 else "",
            "電話": e.get("phone") or "",
            "Email": "", "官方網站": "",
            "等級": pc.get("tier", "一般"),
            "權重": pc.get("weight", 1),
            "狀態": pc.get("status", "已上架"),
            "已核對": "是" if pc.get("verified", True) else "否",
            "核對日": d if pc.get("verified", True) else "",
            "資料來源": pc.get("source_type", "政府開放資料"),
            "來源網址": _source_url(e, srcs),
            "置頂到期": "", "排序": 0,
            "服務標籤": "、".join(cats),
            "名錄ID": e["id"],
        })
    return rows


def to_csv(rows: list[dict], update_only: bool = False) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(HEADER)
    for r in rows:
        if update_only or r.get("_update_only"):
            w.writerow([r[h] if h in UPDATE_FIELDS or (h == "狀態" and r.get("_removed")) else "" for h in HEADER])
        else:
            w.writerow([r[h] for h in HEADER])
    return buf.getvalue().encode("utf-8-sig")


def _write_split(out: Path, stem: str, rows: list[dict], update_only: bool, limit: int) -> list[dict]:
    """寫一個檔；超過上限就依縣市拆。回傳檔案清單。"""
    data = to_csv(rows, update_only)
    if len(data) <= limit or len({r["_city"] for r in rows}) <= 1:
        (out / f"{stem}.csv").write_bytes(data)
        return [{"file": f"{stem}.csv", "rows": len(rows), "bytes": len(data)}]
    files = []
    by_city = defaultdict(list)
    for r in rows:
        by_city[r["_city"]].append(r)
    for city, rs in sorted(by_city.items()):
        d = to_csv(rs, update_only)
        name = f"{stem}-{city}.csv"
        (out / name).write_bytes(d)
        files.append({"file": name, "city": city, "rows": len(rs), "bytes": len(d)})
    return files


def write_all(cfg: dict, ents: list[dict], changes: list[dict], data_date: str, out: Path,
              base_url: str) -> dict:
    """寫 downloads/partners/ 全部檔案並回傳 index。"""
    out.mkdir(parents=True, exist_ok=True)
    limit = int(float(cfg["partners"].get("max_file_mb", 4.5)) * 1024 * 1024)
    rows = build_rows(cfg, ents, data_date)
    by_cat = defaultdict(list)
    for r in rows:
        by_cat[r["_category"]].append(r)
    groups = []
    for cat, rs in sorted(by_cat.items(), key=lambda kv: -len(kv[1])):
        groups.append({
            "category": cat, "rows": len(rs),
            "full": _write_split(out, f"full-{cat}", rs, False, limit),
            "update": _write_split(out, f"update-{cat}", rs, True, limit),
        })
    by_id = {r["_id"]: r for r in rows}
    change_files = []
    for ch in changes[:12]:
        crow = []
        for a in ch["added"]:
            if a["id"] in by_id:
                crow.append(by_id[a["id"]])
        for m in ch["modified"]:
            if m["id"] in by_id:
                crow.append(dict(by_id[m["id"]], _update_only=True))
        for rm in ch["removed"]:
            crow.append({h: "" for h in HEADER} | {"名稱": rm["name"] or "", "狀態": "已下架", "名錄ID": rm["id"],
                                                   "_update_only": True, "_removed": True})
        if not crow:
            continue
        data = to_csv(crow)
        name = f"changes-{ch['date']}.csv"
        if len(data) > limit:  # 第一次（全部新增）太大，改看 full-*.csv
            continue
        (out / name).write_bytes(data)
        change_files.append({"date": ch["date"], "file": name, "rows": len(crow), "bytes": len(data)})

    from urllib.parse import quote

    def url(f):
        return base_url + "downloads/partners/" + quote(f)

    for g in groups:
        for kind in ("full", "update"):
            for f in g[kind]:
                f["url"] = url(f["file"])
    for f in change_files:
        f["url"] = url(f["file"])
    return {"api_version": "v1", "data_date": data_date, "format": "ur-promoter-app 產業名錄 CSV 匯入",
            "header": HEADER, "max_file_bytes": limit,
            "usage": {"full": "新增單位：匯入時選「略過重複」",
                      "update": "刷新既有單位的地區、電話、核對日：匯入時選「以匯入資料更新」",
                      "changes": "某次資料異動：匯入時選「以匯入資料更新」"},
            "categories": groups, "changes": change_files}
