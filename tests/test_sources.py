import pytest

from urdir.sources.companies import collect_companies, weekly_companies
from urdir.sources.roster import collect_roster, parse_roster
from urdir.sources.ur_cases import collect_ur_cases, split_implementers

from .conftest import FakeClient, FakeGcis, fixture_bytes

COMPANIES = {
    "00113850": {"name": "御福都市更新股份有限公司", "items": ["H701010", "H701080", "H701090"]},
    "00015204": {"name": "約明都更服務事業有限公司", "items": ["I103060"]},
    "11111111": {"name": "旺群建設股份有限公司", "items": ["H701010", "H701080"]},
    "22222222": {"name": "達欣工程股份有限公司", "items": ["E101011"]},
    "33333333": {"name": "大有建設股份有限公司", "items": ["H701010"]},
}


def test_split_implementers():
    assert split_implementers("甲公司、乙公司") == ["甲公司", "乙公司"]
    assert split_implementers(" 甲公司 ") == ["甲公司"]
    assert split_implementers(None) == []
    assert split_implementers("璞真建設股份有限公司(變更)") == ["璞真建設股份有限公司"]
    assert split_implementers("擎碧建設股份有限公司(力麒建設") == ["擎碧建設股份有限公司"]
    assert split_implementers("甲公司（前期）、甲公司") == ["甲公司"]


def test_ur_cases_resolve(cfg):
    ind = cfg["industries"]["ur_cases"]
    client = FakeClient({ind["source"]["url"]: fixture_bytes("ur_cases.csv")})
    snap = collect_ur_cases(ind, client, FakeGcis(COMPANIES))
    assert len(snap["cases"]) == 4
    assert snap["cases"][0]["approved_date"] == "2025-08-08"  # 新到舊
    assert snap["cases"][0]["area_m2"] == 3792.68
    multi = [c for c in snap["cases"] if len(c["implementers"]) == 2]
    assert multi and multi[0]["implementers"][1] == "達欣工程股份有限公司"
    assert snap["implementers"]["旺群建設股份有限公司"]["tax_id"] == "11111111"
    assert snap["implementers"]["臺南市政府"] is None
    assert snap["sources"][0]["count"] == 4


def test_roster_land_agent(cfg):
    ind = cfg["industries"]["land_agent"]
    client = FakeClient({ind["sources"][0]["url"]: fixture_bytes("land_agent.csv")})
    snap = collect_roster(ind, client)
    recs = snap["records"]
    assert len(recs) == 3
    r = next(x for x in recs if x["person"] == "張玉霞")
    assert r["city"] == "臺北市" and r["district"] == "萬華區"
    assert r["valid_until"] == "2030-04-23"
    assert r["fax"] == "02 23015955"


def test_roster_default_city_and_big5(cfg):
    srcs = cfg["industries"]["appraiser"]["sources"]
    tc = next(s for s in srcs if s["name"].startswith("臺中市"))
    rows = parse_roster(fixture_bytes("appraiser_tc.csv"), tc)
    assert rows[0]["city"] == "臺中市" and rows[0]["address"].startswith("臺中市南區")
    arch = cfg["industries"]["architect"]["sources"][0]
    rows = parse_roster(fixture_bytes("architect.csv", "cp950"), arch)
    assert rows[0]["person"] == "賴江湖" and rows[0]["city"] == "彰化縣"


def test_roster_broker_tax_id(cfg):
    ind = cfg["industries"]["broker"]
    rows = parse_roster(fixture_bytes("broker.csv"), ind["sources"][0])
    assert len(rows) == 5
    by = {r["office"]: r for r in rows}
    assert by["甲山不動產仲介經紀有限公司"]["tax_id"] == "12345670"
    assert by["乙水不動產仲介經紀商"]["tax_id"] == "23456781"  # 夾空白也取得到
    assert by["乙水不動產仲介經紀商"]["city"] == "臺中市"   # 舊縣名轉新
    assert by["丙川不動產經紀社"]["tax_id"] is None
    assert all(r["person"] is None and r["license_no"] is None for r in rows)
    # 沒設 tax_id 欄位的名冊，紀錄不多出這個鍵（快照維持原樣）
    arch = cfg["industries"]["architect"]["sources"][0]
    assert "tax_id" not in parse_roster(fixture_bytes("architect.csv", "cp950"), arch)[0]


def test_roster_column_mismatch(cfg):
    src = dict(cfg["industries"]["architect"]["sources"][0], columns={"person": "不存在的欄位"})
    with pytest.raises(ValueError, match="欄位對不上"):
        parse_roster(fixture_bytes("architect.csv", "cp950"), src)


def test_companies_collect(cfg, project):
    ind = cfg["industries"]["ur_company"]
    snap = collect_companies(ind, FakeGcis(COMPANIES))
    assert set(snap["companies"]) == {"00113850", "00015204"}
    assert snap["companies"]["00113850"]["matched"] == ["item", "name"]
    assert snap["companies"]["00015204"]["matched"] == ["name"]
    broad = collect_companies(ind, FakeGcis(COMPANIES), broad=True)
    assert "11111111" in broad["companies"]       # 建設公司有登記都更業
    assert "33333333" not in broad["companies"]   # 沒登記不收
    assert (project / ".cache" / "broad_items.json").exists()


def test_companies_weekly(cfg):
    ind = cfg["industries"]["ur_company"]
    prev = {"companies": {"00015204": {"tax_id": "00015204", "name": "約明都更服務事業有限公司", "matched": ["name"]}}}
    companies = dict(COMPANIES)
    companies["00015204"] = dict(companies["00015204"], status="解散")
    gcis = FakeGcis(companies, changed={"11111111": "旺群建設股份有限公司", "00015204": "約明",
                                        "33333333": "大有建設股份有限公司"})
    snap, summary = weekly_companies(ind, gcis, prev)
    assert summary["added"] == ["11111111"]
    assert summary["removed"] == ["00015204"]
    assert set(snap["companies"]) == {"11111111"}
