"""經濟部商工登記開放 API（只用免授權 IP 的端點）。"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from .http import HttpClient
from .normalize import iso_to_roc7, name_key, roc_to_iso

log = logging.getLogger(__name__)


class Gcis:
    def __init__(self, cfg: dict, client: HttpClient):
        g = cfg["gcis"]
        self.base = g["base_url"].rstrip("/")
        self.apis = g["apis"]
        self.page = int(g.get("page_size", 1000))
        self.client = client

    def _get(self, api: str, flt: str, skip: int = 0, top: int | None = None):
        params = {"$format": "json", "$filter": flt, "$skip": skip, "$top": top or self.page}
        return self.client.get_json(f"{self.base}/{self.apis[api]}", params)

    def _paged(self, api: str, flt: str, limit: int | None = None):
        skip = 0
        while True:
            rows = self._get(api, flt, skip)
            yield from rows
            skip += len(rows)
            if len(rows) < self.page or (limit and skip >= limit) or skip >= 500000:
                break

    # ── 查詢 ────────────────────────────────────────────
    def search_name(self, keyword: str, status: str = "01", limit: int | None = None) -> list[dict]:
        """公司名稱含 keyword 的公司（預設只取核准設立）。"""
        flt = f"Company_Name like {keyword} and Company_Status eq {status}"
        return list(self._paged("keyword", flt, limit))

    def find_exact(self, name: str) -> dict | None:
        """名稱完全相同的核准設立公司；找不到回 None。"""
        key = name_key(name)
        for row in self._get("keyword", f"Company_Name like {name} and Company_Status eq 01", top=50):
            if name_key(row.get("Company_Name")) == key:
                return row
        return None

    def business_items(self, tax_id: str) -> dict | None:
        """應用三：回傳 {name, status, items:[代碼...]}，查無回 None。"""
        rows = self._get("items", f"Business_Accounting_NO eq {tax_id}", top=50)
        if not rows:
            return None
        r = rows[0]
        items = [b.get("Business_Item") for b in (r.get("Cmp_Business") or []) if b.get("Business_Item")]
        return {"name": r.get("Company_Name"), "status": r.get("Company_Status_Desc"), "items": items}

    def detail(self, tax_id: str) -> dict | None:
        rows = self._get("detail", f"Business_Accounting_NO eq {tax_id}", top=50)
        return rows[0] if rows else None

    def business_detail(self, tax_id: str) -> dict | None:
        """商業登記（商號、行號）基本資料；沒設定這個 API 或查無回 None。"""
        if "business" not in self.apis:
            return None
        rows = self._get("business", f"President_No eq {tax_id}", top=50)
        return rows[0] if rows else None

    def registered_name(self, tax_id: str) -> str | None:
        """依統編查登記名稱：先查公司登記，查無再查商業登記。"""
        row = self.detail(tax_id)
        if row and row.get("Company_Name"):
            return row["Company_Name"]
        row = self.business_detail(tax_id)
        return (row or {}).get("Business_Name") or None

    def changed_on(self, day: date) -> list[dict]:
        return list(self._paged("changes", f"Change_Of_Approval_Data eq {iso_to_roc7(day)}"))

    def changed_since(self, days: int, today: date | None = None) -> dict[str, str]:
        """過去 N 天有異動的公司 {統編: 名稱}。"""
        today = today or date.today()
        out: dict[str, str] = {}
        for i in range(1, days + 1):
            d = today - timedelta(days=i)
            for row in self.changed_on(d):
                out[row["Business_Accounting_NO"]] = row.get("Company_Name", "")
        return out


def company_record(row: dict) -> dict:
    """關鍵字或應用一的回傳轉成快照格式。"""
    return {
        "tax_id": row["Business_Accounting_NO"],
        "name": row.get("Company_Name"),
        "status": row.get("Company_Status_Desc"),
        "capital": row.get("Capital_Stock_Amount"),
        "paid_in_capital": row.get("Paid_In_Capital_Amount"),
        "representative": row.get("Responsible_Name") or None,
        "address": row.get("Company_Location") or None,
        "register_org": row.get("Register_Organization_Desc") or None,
        "setup_date": roc_to_iso(row.get("Company_Setup_Date")),
        "last_change_date": roc_to_iso(row.get("Change_Of_Approval_Data")),
    }
