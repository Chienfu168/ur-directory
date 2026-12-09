import csv
import io

from urdir import config as C
from urdir import merge
from urdir.partners import HEADER, build_rows, to_csv, write_all

from .test_pipeline import _collect

# 平台「產業名錄」匯出檔的標題（ur-promoter-app partners_export）
PLATFORM_HEADER = ["名稱", "分類", "地區", "標語", "簡介", "聯絡人", "電話", "Email", "官方網站", "等級", "權重",
                   "狀態", "已核對", "核對日", "資料來源", "來源網址", "置頂到期", "排序", "服務標籤"]


def _read(data: bytes) -> list[dict]:
    assert data.startswith(b"\xef\xbb\xbf")
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


def _ents(cfg):
    _collect(cfg, "2026-12-06")
    merge.run(cfg, today="2026-12-06")
    return C.read_jsonl(C.DATA / "entities.jsonl")


def test_header_matches_platform_export():
    assert HEADER[:len(PLATFORM_HEADER)] == PLATFORM_HEADER
    assert HEADER[len(PLATFORM_HEADER):] == ["名錄ID"]


def test_rows_mapping(cfg, project):
    rows = {r["_id"]: r for r in build_rows(cfg, _ents(cfg), "2026-12-06")}
    # 實施者＋公司
    wq = rows["co-11111111"]
    assert wq["分類"] == "實施者" and wq["標語"] == "都更實施者・核定 2 案"
    assert "內政部核定都更事業計畫 2 案" in wq["簡介"]
    # 登記都更業但沒有核定案件 → 都更規劃
    yf = rows["co-00113850"]
    assert yf["分類"] == "都更規劃" and yf["服務標籤"] == "都更規劃"
    assert yf["地區"].startswith("台北市")          # 平台慣用「台」
    assert yf["已核對"] == "是" and yf["核對日"] == "2026-12-06"
    # 共同事務所：兩位地政士，聯絡人留空
    office = next(r for r in rows.values() if r["名稱"] == "力文聯合事務所")
    assert office["分類"] == "地政士" and office["聯絡人"] == ""
    assert "張玉霞（地政士）" in office["簡介"] and office["來源網址"].endswith("/25111")
    # 都市更新會、政府機關不匯出
    names = {r["名稱"] for r in rows.values()}
    assert "臺南市政府" not in names
    assert not any("更新會" in n for n in names)


def test_duplicate_names_get_city(cfg, project):
    ents = _ents(cfg)
    a = next(e for e in ents if e["name"] == "力文聯合事務所")
    b = dict(a, id="of-0000000000", city="高雄市", district="苓雅區")
    rows = build_rows(cfg, ents + [b], "2026-12-06")
    names = sorted(r["名稱"] for r in rows if r["名稱"].startswith("力文"))
    assert names == ["力文聯合事務所（台北市）", "力文聯合事務所（高雄市）"]


def test_update_only_keeps_curated_fields_blank(cfg, project):
    rows = build_rows(cfg, _ents(cfg), "2026-12-06")
    out = _read(to_csv(rows, update_only=True))
    r = out[0]
    for h in ("分類", "標語", "簡介", "等級", "權重", "狀態", "排序", "服務標籤"):
        assert r[h] == "", h
    assert r["名稱"] and r["核對日"] == "2026-12-06" and r["名錄ID"]


def test_write_all_changes_and_split(cfg, project):
    ents = _ents(cfg)
    changes = [{"date": "2026-12-13", "previous_count": 1, "count": 1,
                "added": [{"id": "co-11111111", "name": "旺群建設股份有限公司"}],
                "modified": [{"id": "co-00113850", "name": "御福都市更新股份有限公司", "fields": ["address"]}],
                "removed": [{"id": "of-ffffffffff", "name": "已歇業地政士事務所", "roles": ["land_agent"]}]}]
    cfg["partners"]["max_file_mb"] = 0.0005  # 約 500 bytes，強迫拆檔
    out = project / "site" / "downloads" / "partners"
    idx = write_all(cfg, ents, changes, "2026-12-13", out, "https://example.test/")
    land = next(g for g in idx["categories"] if g["category"] == "地政士")
    assert len(land["full"]) >= 1 and all(f["url"].startswith("https://example.test/downloads/partners/") for f in land["full"])
    assert idx["changes"] == []  # 異動檔也超過上限 → 不產生
    cfg["partners"]["max_file_mb"] = 4.5
    idx = write_all(cfg, ents, changes, "2026-12-13", out, "https://example.test/")
    ch = _read((out / idx["changes"][0]["file"]).read_bytes())
    by_name = {r["名稱"]: r for r in ch}
    assert by_name["旺群建設股份有限公司"]["簡介"]               # 新增：完整欄位
    assert by_name["御福都市更新股份有限公司"]["簡介"] == ""      # 修改：只有事實欄位
    assert by_name["已歇業地政士事務所"]["狀態"] == "已下架"
    assert by_name["已歇業地政士事務所"]["名錄ID"] == "of-ffffffffff"


def _ent(**kw):
    e = {"id": "of-x", "kind": "office", "name": "甲事務所", "roles": ["appraiser"], "city": "臺北市",
         "district": "大安區", "address": None, "phone": None, "fax": None, "tax_id": None, "company": None,
         "people": [], "stats": None, "sources": [], "updated_at": "2026-12-06"}
    return e | kw


def test_role_partner_settings_and_legacy():
    from urdir.partners import role_partner
    cfg = {"partners": {"category_by_role": {"a": "甲", "b": "乙"}},
           "roles": {"a": {"label": "A"}, "b": {"label": "B", "partner": {"priority": 5}},
                     "c": {"label": "C", "partner": {"category": "丙"}}, "d": {"label": "D"}}}
    rp = role_partner(cfg)
    assert list(rp) == ["b", "a", "c"]                     # b 改成 5 排最前；d 沒分類不匯出
    assert rp["b"]["category"] == "乙" and rp["c"]["priority"] == 1002


def test_tagline_template_and_fallback(cfg):
    from urdir.partners import _tagline, role_partner
    labels = {k: v["label"] for k, v in cfg["roles"].items()}
    rp = role_partner(cfg)
    rp["appraiser"] = rp["appraiser"] | {"tagline": "{city}{label}・{extra.grade}等"}
    assert _tagline(_ent(extra={"appraiser": {"grade": "甲"}}), labels, "appraiser", rp) == "臺北市不動產估價師・甲等"
    # 範本用到的值沒有 → 預設規則
    assert _tagline(_ent(), labels, "appraiser", rp) == "開業不動產估價師"
    two = _ent(people=[{"name": "甲", "role": "appraiser"}, {"name": "乙", "role": "appraiser"}])
    assert _tagline(two, labels, "appraiser", rp) == "不動產估價師・2 位執業"
    imp = _ent(roles=["implementer"], stats={"cases_approved": 3})
    assert _tagline(imp, labels, "implementer", rp) == "都更實施者・核定 3 案"


def test_role_without_category_not_exported(cfg, project):
    cfg["roles"]["appraiser"].pop("partner")
    rows = build_rows(cfg, _ents(cfg), "2026-12-06")
    assert rows and all(r["分類"] != "估價師" for r in rows)
