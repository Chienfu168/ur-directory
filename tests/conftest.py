"""測試共用：假的 HTTP client 與 GCIS，不連網；每個測試用獨立的專案根目錄。"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"


class FakeClient:
    def __init__(self, files: dict[str, bytes]):
        self.files = files
        self.calls = []

    def get_bytes(self, url, params=None):
        self.calls.append(url)
        return self.files[url]


class FakeGcis:
    """模擬 GCIS：companies = {統編: {name, items, status, address...}}。"""

    def __init__(self, companies: dict[str, dict], changed: dict[str, str] | None = None,
                 businesses: dict[str, str] | None = None):
        self.companies = companies
        self.changed = changed or {}
        self.businesses = businesses or {}   # 商號 {統編: 名稱}
        self.lookups = []

    def _row(self, tax_id, c):
        return {"Business_Accounting_NO": tax_id, "Company_Name": c["name"],
                "Company_Status_Desc": c.get("status", "核准設立"), "Capital_Stock_Amount": c.get("capital", 1000000),
                "Paid_In_Capital_Amount": c.get("capital", 1000000), "Responsible_Name": c.get("rep", "王小明"),
                "Company_Location": c.get("address", "臺北市中正區重慶南路1段1號"),
                "Register_Organization_Desc": "臺北市政府", "Company_Setup_Date": "1100101",
                "Change_Of_Approval_Data": "1150101"}

    def search_name(self, keyword, status="01", limit=None):
        return [self._row(t, c) for t, c in self.companies.items()
                if keyword in c["name"] and c.get("status", "核准設立") == "核准設立"]

    def find_exact(self, name):
        for t, c in self.companies.items():
            if c["name"] == name:
                return self._row(t, c)
        return None

    def business_items(self, tax_id):
        c = self.companies.get(tax_id)
        if not c:
            return None
        return {"name": c["name"], "status": c.get("status", "核准設立"), "items": c.get("items", [])}

    def detail(self, tax_id):
        c = self.companies.get(tax_id)
        return self._row(tax_id, c) if c else None

    def registered_name(self, tax_id):
        self.lookups.append(tax_id)
        c = self.companies.get(tax_id)
        return c["name"] if c else self.businesses.get(tax_id)

    def changed_since(self, days, today=None):
        return dict(self.changed)


@pytest.fixture
def project(tmp_path, monkeypatch):
    """複製 config 與 schemas 到暫存資料夾，把 urdir.config 的路徑指過去。"""
    from urdir import config as C

    shutil.copytree(REPO / "config", tmp_path / "config")
    shutil.copytree(REPO / "schemas", tmp_path / "schemas")
    for name, sub in (("ROOT", None), ("CONFIG_PATH", "config/industries.yaml"), ("DATA", "data"),
                      ("SOURCES", "data/sources"), ("CHANGES", "data/changes"), ("SCHEMAS", "schemas"),
                      ("SITE", "site"), ("CACHE", ".cache")):
        monkeypatch.setattr(C, name, tmp_path / sub if sub else tmp_path)
    return tmp_path


@pytest.fixture
def cfg(project):
    from urdir.config import load_config
    return load_config()


def fixture_bytes(name: str, encoding: str = "utf-8-sig") -> bytes:
    return (FIX / name).read_text(encoding="utf-8").encode(encoding)
