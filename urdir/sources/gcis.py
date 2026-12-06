"""來源：經濟部商業發展署 商工登記公示資料 OpenData API（data.gcis.nat.gov.tw）"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from .. import common as C
from ..ids import company_id

API = "https://data.gcis.nat.gov.tw/od/data/api/"
KEYWORD = "6BBA2268-1367-4B42-9CCA-BC17499EBE8C"   # 公司登記關鍵字查詢
BASIC = "5F64D864-61CB-4D0D-8AD9-492047CC1EA6"     # 公司登記基本資料-應用一
ITEMS = "236EE382-4942-41A9-BD03-CA0709025E7C"     # 公司登記基本資料-應用三（營業項目）
CHANGES = "4347A009-6489-4F19-AC79-78F366BE7976"   # 公司資料異動查詢（依核准變更日）

ACTIVE = {"01"}
# 查同名公司時依序嘗試的狀態：核准設立、已命令解散、解散、合併解散、廢止、廢止登記、解散已清算完結
NAME_LOOKUP_STATUSES = ("01", "02", "04", "07", "09", "10", "11")


def get(api, flt, skip=0, top=1000):
    r = C.http_get(API + api, {"$format": "json", "$filter": flt, "$skip": skip, "$top": top})
    t = r.text.strip()
    return json.loads(t) if t else []


def keyword_sweep(kw: str) -> list[dict]:
    """名稱含 kw 的核准設立公司（快取 30 天）"""
    name = f"gcis_kw_{C.safe_name(kw)}.json"
    f = C.cached(name, 30)
    if f:
        return json.loads(f.read_text("utf-8"))
    rows, skip = [], 0
    while True:
        batch = get(KEYWORD, f"Company_Name like {kw} and Company_Status eq 01", skip)
        rows += batch
        if len(batch) < 1000:
            break
        skip += 1000
        C.pause(2)
    C.log(f"    「{kw}」{len(rows)} 家")
    C.cache_path(name).write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
    return rows


class Items:
    """應用三：營業項目＋狀態（jsonl 快取，可中斷續跑；快取 30 天）"""

    def __init__(self):
        self.path = C.cache_path("gcis_items.jsonl")
        self.d: dict[str, dict] = {}
        if self.path.exists() and not C.REFRESH:
            cutoff = (date.today() - timedelta(days=30)).isoformat()
            for line in self.path.read_text("utf-8").splitlines():
                if line.strip():
                    o = json.loads(line)
                    if o.get("at", "") >= cutoff:
                        self.d[o["ban"]] = o

    def get(self, ban: str) -> dict | None:
        return self.d.get(ban)

    def fetch(self, bans, force=False):
        todo = [b for b in dict.fromkeys(bans) if force or b not in self.d]
        if not todo:
            return
        C.log(f"    查營業項目：{len(todo)} 家")
        with self.path.open("a", encoding="utf-8") as fh:
            for n, ban in enumerate(todo, 1):
                try:
                    a = get(ITEMS, f"Business_Accounting_NO eq {ban}", 0, 50)
                except Exception as e:  # noqa: BLE001
                    C.log(f"    ! {ban} 查詢失敗：{e}")
                    continue
                x = a[0] if a else {}
                o = {
                    "ban": ban,
                    "name": x.get("Company_Name"),
                    "status": x.get("Company_Status"),
                    "status_text": x.get("Company_Status_Desc"),
                    "codes": sorted({(b.get("Business_Item") or "").strip() for b in (x.get("Cmp_Business") or [])} - {""}),
                    "at": C.TODAY,
                }
                self.d[ban] = o
                fh.write(json.dumps(o, ensure_ascii=False) + "\n")
                if n % 100 == 0:
                    fh.flush()
                    C.log(f"      {n}/{len(todo)}")
                C.pause()


def basic(ban: str) -> dict:
    """應用一：代表人、地址、資本額等（快取 30 天）"""
    name = f"gcis_basic_{ban}.json"
    f = C.cached(name, 30)
    if f:
        return json.loads(f.read_text("utf-8"))
    a = get(BASIC, f"Business_Accounting_NO eq {ban}", 0, 10)
    x = a[0] if a else {}
    C.cache_path(name).write_text(json.dumps(x, ensure_ascii=False), "utf-8")
    C.pause()
    return x


def name_lookup(name: str) -> dict | None:
    """以完整公司名稱找統編（含已解散），找不到傳回 None"""
    fname = f"gcis_name_{C.safe_name(name)}.json"
    f = C.cached(fname, 30)
    if f:
        hits = json.loads(f.read_text("utf-8"))
    else:
        hits = []
        for st in NAME_LOOKUP_STATUSES:
            hits += get(KEYWORD, f"Company_Name like {name} and Company_Status eq {st}", 0, 50)
            if any(h.get("Company_Name") == name for h in hits):
                break
            C.pause()
        C.cache_path(fname).write_text(json.dumps(hits, ensure_ascii=False), "utf-8")
    exact = [h for h in hits if h.get("Company_Name") == name]
    if not exact:
        return None
    return sorted(exact, key=lambda h: h.get("Company_Status") != "01")[0]


def changed_bans(since: date, until: date) -> list[str]:
    """核准變更日落在 [since, until] 的公司統編"""
    bans = []
    d = since
    while d <= until:
        roc = f"{d.year - 1911:03d}{d.month:02d}{d.day:02d}"
        skip = 0
        while True:
            batch = get(CHANGES, f"Change_Of_Approval_Data eq {roc}", skip)
            bans += [b["Business_Accounting_NO"] for b in batch if b.get("Business_Accounting_NO")]
            if len(batch) < 1000:
                break
            skip += 1000
        C.log(f"    {d.isoformat()} 異動 {len(bans)} 家（累計）")
        d += timedelta(days=1)
        C.pause()
    return list(dict.fromkeys(bans))


# ---------------------------------------------------------------- 轉成來源紀錄
def company_fields(c: dict, items: dict | None = None) -> dict:
    """keyword/應用一 的公司資料 → 對象欄位"""
    addr = C.clean(c.get("Company_Location"))
    city, dist = C.city_district(addr) if addr else ("", "")
    status = (items or {}).get("status") or c.get("Company_Status")
    status_text = (items or {}).get("status_text") or c.get("Company_Status_Desc")
    if status:
        st = "active" if status in ACTIVE else "inactive"
    elif status_text:
        st = "active" if status_text == "核准設立" else "inactive"
    else:
        st = "unknown"
    return {
        "name": C.clean(c.get("Company_Name")) or (items or {}).get("name"),
        "ban": c.get("Business_Accounting_NO"),
        "representative": C.clean(c.get("Responsible_Name")),
        "address": addr,
        "city": city or None,
        "district": dist or None,
        "status": st,
        "status_text": status_text,
        "capital": C.to_int(c.get("Capital_Stock_Amount")),
        "paid_in_capital": C.to_int(c.get("Paid_In_Capital_Amount")),
        "established": C.iso_date(c.get("Company_Setup_Date")),
        "business_codes": (items or {}).get("codes", []),
    }


def classify(name: str, codes, ind) -> tuple[str, str] | None:
    """依設定判斷是否收錄 → (basis, detail) 或 None"""
    wanted = set(ind.get("business_codes", []))
    name_hit = any(k in (name or "") for k in ind.get("keywords", []))
    has_code = bool(set(codes) & wanted)
    consultant = re.search(ind.get("consultant_pattern", "顧問|規劃|服務|管理|整合"), name or "")
    if has_code:
        return "business_code", ("顧問／整合" if consultant else "實施者／事業機構")
    if name_hit and not ind.get("require_code", False):
        return "name", ("顧問／整合（名稱）" if consultant else "名稱相關，未登記指定營業項目")
    return None


def make_record(ind, fields, basis, detail) -> dict:
    return {
        "id": company_id(fields["ban"]),
        "kind": "company",
        "fields": fields,
        "role": {"role": ind["id"], "label": ind["name"], "basis": basis, "detail": detail, "source": "gcis"},
        "source": "gcis",
        "fetched": C.TODAY,
    }


def collect(ind, items: Items, broad=False) -> list[dict]:
    kws = list(ind.get("keywords", []))
    broad_kws = list(ind.get("broad_keywords", [])) if broad else []
    found: dict[str, dict] = {}
    for kw in kws + broad_kws:
        for r in keyword_sweep(kw):
            found.setdefault(r["Business_Accounting_NO"], r)
    items.fetch(list(found))
    out = []
    for ban, c in found.items():
        it = items.get(ban) or {}
        cl = classify(c.get("Company_Name"), it.get("codes", []), ind)
        if not cl:
            continue
        out.append(make_record(ind, company_fields(c, it), *cl))
    return out


def update_incremental(ind, existing: list[dict], bans: list[str], items: Items) -> tuple[list[dict], dict]:
    """把異動公司重新判斷後更新到該產業的來源紀錄；傳回 (新紀錄, 統計)"""
    by_id = {r["id"]: r for r in existing}
    stats = {"added": 0, "updated": 0, "removed": 0}
    for ban in bans:
        it = items.get(ban)
        if not it:
            continue
        rid = company_id(ban)
        cl = classify(it.get("name"), it.get("codes", []), ind)
        if not cl or it.get("status") not in ACTIVE:
            # 不再符合（拿掉營業項目）或已非核准設立 → 移除
            if rid in by_id:
                del by_id[rid]
                stats["removed"] += 1
            continue
        try:
            b = basic(ban)
        except Exception as e:  # noqa: BLE001
            C.log(f"    ! {ban} 基本資料失敗：{e}")
            continue
        rec = make_record(ind, company_fields(b or {"Business_Accounting_NO": ban, "Company_Name": it.get("name")}, it), *cl)
        stats["updated" if rid in by_id else "added"] += 1
        by_id[rid] = rec
    return list(by_id.values()), stats
