"""第 5 階段：來源格式（xlsx、json、分頁）、產業類型登記表、各產業排程。"""
import io
import json
from datetime import datetime

import pytest

from urdir import config as C
from urdir import merge
from urdir.sources import COLLECTORS, Job, collect, register, write_warnings
from urdir.sources.roster import collect_roster, fetch_rows, parse_rows, parse_roster

from .conftest import FakeClient, FakeGcis

COLS = {"office": "事務所", "address": "地址", "person": "姓名", "tax_id": "統編",
        "extra": {"grade": "等級"}}


def _xlsx() -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.title = "說明"
    ws = wb.create_sheet("名冊")
    ws.append(["114 年營造業名冊"])                       # 標題列，表頭在第 2 列
    ws.append(["事務所", "地址", "姓名", "統編", "等級", "登記日"])
    ws.append(["甲營造有限公司", "臺北市中正區1號", "王甲", 12345670.0, "甲", datetime(2020, 5, 1)])
    ws.append([None, None, None, None, None, None])       # 空列略過
    ws.append(["乙營造", "新北市板橋區2號", None, None, "乙", None])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_xlsx_sheet_and_header_row():
    src = {"name": "營造業", "format": "xlsx", "sheet": "名冊", "header_row": 2, "columns": COLS}
    rows = parse_roster(_xlsx(), src)
    assert [r["office"] for r in rows] == ["甲營造有限公司", "乙營造"]
    assert rows[0]["tax_id"] == "12345670"            # Excel 數字 12345670.0 → 文字
    assert rows[0]["extra"] == {"grade": "甲"} and rows[0]["city"] == "臺北市"
    assert rows[1]["tax_id"] is None
    # 表頭列設錯就對不上欄位
    with pytest.raises(ValueError, match="欄位對不上"):
        parse_roster(_xlsx(), src | {"header_row": 1})


JSON_SRC = {"name": "技師", "format": "json", "records_path": "result.items",
            "columns": {"person": "name", "license_no": "license.no", "office": "office.name",
                        "address": "office.address", "extra": {"fields": "fields"}}}


def _page(items):
    return json.dumps({"result": {"total": 3, "items": items}}, ensure_ascii=False).encode("utf-8")


ITEMS = [
    {"name": "林一", "license": {"no": "技字001"}, "office": {"name": "一號技師事務所", "address": "臺中市西區1號"},
     "fields": ["結構", "土木"]},
    {"name": "陳二", "license": {"no": "技字002"}, "office": {"name": "二號技師事務所", "address": "高雄市前金區2號"},
     "fields": []},
    {"name": "張三", "license": {"no": "技字003"}, "office": {"name": "一號技師事務所", "address": "臺中市西區1號"}},
]


def test_json_records_path_and_flatten():
    rows = parse_roster(_page(ITEMS), JSON_SRC)
    assert rows[0]["license_no"] == "技字001" and rows[0]["office"] == "一號技師事務所"
    assert rows[0]["extra"] == {"fields": "結構、土木"}  # 陣列用「、」接
    assert rows[1]["extra"] == {} and rows[2]["city"] == "臺中市"
    with pytest.raises(ValueError, match="不是陣列"):
        parse_roster(_page(ITEMS), JSON_SRC | {"records_path": "result.total"})


class PagedClient:
    """依 page 參數回傳不同頁。"""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get_bytes(self, url, params=None):
        self.calls.append(dict(params or {}))
        i = params["page"] - 1
        return _page(self.pages[i] if i < len(self.pages) else [])


def test_json_paging_stops_on_short_page():
    src = JSON_SRC | {"url": "https://x/api", "params": {"type": "structural"},
                      "paging": {"param": "page", "start": 1, "size_param": "limit", "size": 2}}
    client = PagedClient([ITEMS[:2], ITEMS[2:]])
    names, rows = fetch_rows(src, client)
    assert len(rows) == 3 and len(client.calls) == 2      # 第 2 頁不足 2 筆就停
    assert client.calls[0] == {"type": "structural", "page": 1, "limit": 2}
    assert "office.name" in names
    assert len(parse_rows(names, rows, src)) == 3


def test_json_paging_max_pages_is_an_error():
    src = JSON_SRC | {"url": "https://x/api", "paging": {"param": "page", "size": 1, "max_pages": 2}}
    with pytest.raises(ValueError, match="max_pages"):
        fetch_rows(src, PagedClient([ITEMS[:1], ITEMS[1:2], ITEMS[2:]]))


def test_collect_roster_mixes_formats():
    """同一產業的來源可以各自是 csv、xlsx。"""
    csv_bytes = "事務所,地址,姓名,統編,等級\n丙營造,臺南市東區3號,李丙,,丙\n".encode("utf-8")
    ind = {"sources": [
        {"name": "臺南市", "url": "https://a/csv", "columns": COLS},
        {"name": "臺北市", "url": "https://a/xlsx", "format": "xlsx", "sheet": "名冊", "header_row": 2, "columns": COLS},
    ]}
    snap = collect_roster(ind, FakeClient({"https://a/csv": csv_bytes, "https://a/xlsx": _xlsx()}))
    assert sorted(r["office"] for r in snap["records"]) == ["丙營造", "乙營造", "甲營造有限公司"]
    assert [s["count"] for s in snap["sources"]] == [1, 2]


def test_registry_custom_type_flows_through_merge(cfg, project):
    """新類型只要登記抓取函式；輸出 records 就走名冊的合併。"""
    @register("static_list")
    def _static(job: Job) -> dict:
        return {"sources": [{"name": "手動清單", "count": len(job.ind["items"])}],
                "records": [dict(r, source="手動清單") for r in job.ind["items"]]}

    try:
        cfg["roles"]["trust"] = {"label": "都更信託", "description": "測試"}
        cfg["industries"] = {"trust": {
            "key": "trust", "label": "都更信託", "type": "static_list", "enabled": True, "role": "trust",
            "items": [{"office": "某某商業銀行", "city": "臺北市", "district": None, "address": None,
                       "tax_id": "03244509", "person": None}]}}
        res = collect(cfg, client=FakeClient({}), gcis=FakeGcis({}), today="2026-12-09")
        assert res == {"trust": 1}
        ents, _ = merge.build(cfg, merge.load_snapshots(cfg))
        e = ents["co-03244509"]
        assert e["roles"] == ["trust"] and e["kind"] == "company"
    finally:
        COLLECTORS.pop("static_list", None)


def test_unknown_type_fails_only_that_industry(cfg, project):
    cfg["industries"] = {"x": {"key": "x", "label": "X", "type": "nope", "enabled": True}}
    res = collect(cfg, client=FakeClient({}), gcis=FakeGcis({}), today="2026-12-09")
    assert res["x"].startswith("失敗：不認得的產業類型：nope")


def test_due_industries(cfg):
    inds = cfg["industries"]
    inds["architect"]["schedule"] = "quarterly"
    inds["appraiser"]["schedule"] = "weekly"
    inds["broker"]["schedule"] = "manual"
    assert C.due_industries(cfg, "weekly", 2) == ["appraiser"]
    feb = C.due_industries(cfg, "monthly", 2)
    assert "appraiser" in feb and "land_agent" in feb
    assert "architect" not in feb and "broker" not in feb
    assert "architect" in C.due_industries(cfg, "monthly", 4)


def test_schedule_value_checked(project):
    path = project / "config" / "industries.yaml"
    text = path.read_text(encoding="utf-8").replace("    role: architect\n", "    role: architect\n    schedule: daily\n", 1)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit, match="schedule"):
        C.load_config()


def test_weekly_and_collect_warnings_both_reach_summary(cfg, project):
    """每週排程先跑 weekly 再跑 collect：兩邊的警告都要出現在資料 PR 內文。"""
    from urdir.sources import WEEKLY_WARNINGS
    write_warnings("2026-12-09", ["ur_company：少 50%"], WEEKLY_WARNINGS)
    write_warnings("2026-12-09", ["appraiser：抓取失敗"])
    write_warnings("2026-12-09", [])                       # 再跑一次 collect 沒警告：只清自己的檔
    assert (C.CACHE / WEEKLY_WARNINGS).exists() and not (C.CACHE / "collect-warnings.md").exists()
    write_warnings("2026-12-09", ["appraiser：抓取失敗"])
    merge.run(cfg, today="2026-12-09")
    text = (C.CACHE / "merge-summary.md").read_text(encoding="utf-8")
    assert "ur_company：少 50%" in text and "appraiser：抓取失敗" in text


def test_query_appended_to_url_with_existing_query(monkeypatch):
    from urdir.http import HttpClient

    seen = []

    class R:
        status_code = 200
        content = b"ok"

        def raise_for_status(self):
            pass

    c = HttpClient()
    monkeypatch.setattr(c.session, "get", lambda url, timeout: seen.append(url) or R())
    c.get_bytes("https://x/api?rid=1", {"page": 2})
    assert seen == ["https://x/api?rid=1&page=2"]
