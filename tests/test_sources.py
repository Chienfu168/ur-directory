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
    # extra＋map：Y/N 換成文字、多欄用「、」接、空值不放
    assert by["乙水不動產仲介經紀商"]["extra"] == {"services": "仲介、代銷", "representative": "陳乙水",
                                                 "org_type": "商號"}
    assert by["旺群建設股份有限公司"]["extra"]["services"] == "代銷"
    # 沒設 tax_id、extra 的名冊，紀錄不多出這些鍵（快照維持原樣）
    arch = cfg["industries"]["architect"]["sources"][0]
    rec = parse_roster(fixture_bytes("architect.csv", "cp950"), arch)[0]
    assert "tax_id" not in rec and "extra" not in rec


def test_roster_filters(cfg):
    src = dict(cfg["industries"]["broker"]["sources"][0])
    rows = parse_roster(fixture_bytes("broker.csv"), src | {"filters": [{"column": "organizational_type", "in": ["公司"]}]})
    assert len(rows) == 3 and all(r["extra"]["org_type"] == "公司" for r in rows)
    rows = parse_roster(fixture_bytes("broker.csv"), src | {"filters": [
        {"column": "BusinessAdministrationNumber", "not_empty": True},
        {"column": "businessitems_real_estate_broking", "not_in": ["N"]}]})
    assert sorted(r["office"] for r in rows) == ["乙水不動產仲介經紀商", "甲山不動產仲介經紀有限公司", "甲山不動產仲介經紀有限公司"]
    with pytest.raises(ValueError, match="欄位對不上"):
        parse_roster(fixture_bytes("broker.csv"), src | {"filters": [{"column": "不存在", "in": ["x"]}]})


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


def test_repair_lost_characters_in_names():
    from urdir.sources.roster import repair_names
    gcis = FakeGcis({"50984687": {"name": "滙丞廣告股份有限公司"}, "11112222": {"name": "完全改名有限公司"}},
                    businesses={"81390400": "衆信不動產仲介企業社"})
    recs = [{"office": "?丞廣告股份有限公司", "tax_id": "50984687"},
            {"office": "?丞廣告股份有限公司", "tax_id": "50984687"},      # 同統編只查一次
            {"office": "?信不動產仲介企業社", "tax_id": "81390400"},      # 商號查商業登記
            {"office": "�月地產有限公司", "tax_id": "11112222"},     # 登記名稱對不上 → 不換
            {"office": "?無統編不動產", "tax_id": None},
            {"office": "正常名稱有限公司", "tax_id": "99999999"}]            # 沒有遺失字元 → 不查
    fixed, missed = repair_names(recs, gcis)
    assert fixed == 3
    assert [r["office"] for r in recs[:3]] == ["滙丞廣告股份有限公司"] * 2 + ["衆信不動產仲介企業社"]
    assert missed == ["�月地產有限公司", "?無統編不動產"]
    assert gcis.lookups == ["50984687", "81390400", "11112222"]


def test_repair_names_in_collect_and_lookup_failure(cfg):
    ind = cfg["industries"]["broker"]
    data = fixture_bytes("broker.csv").decode("utf-8-sig").replace("乙水不動產仲介經紀商", "乙?不動產仲介經紀商")

    class Broken(FakeGcis):
        def registered_name(self, tax_id):
            raise RuntimeError("系統忙碌")

    client = FakeClient({ind["sources"][0]["url"]: data.encode("utf-8")})
    ok = collect_roster(ind, client, FakeGcis({}, businesses={"23456781": "乙水不動產仲介經紀商"}))
    assert any(r["office"] == "乙水不動產仲介經紀商" for r in ok["records"])
    assert ok["sources"][0]["names_repaired"] == 1 and ok["sources"][0]["names_unrepaired"] == []
    bad = collect_roster(ind, client, Broken({}))                      # 查詢失敗：保留原名、來源照常
    assert bad["sources"][0]["count"] == 5 and bad["sources"][0]["names_unrepaired"] == ["乙?不動產仲介經紀商"]


def test_contractor_regex_filter(cfg):
    srcs = cfg["industries"]["contractor"]["sources"]
    assert all(s["filters"] == srcs[0]["filters"] for s in srcs)       # YAML 錨點共用設定
    rows = parse_roster(fixture_bytes("gcis_e.csv"), srcs[0])
    assert [r["office"] for r in rows] == ["旺群建設股份有限公司", "甲木營造有限公司"]
    assert rows[1]["tax_id"] == "44445555" and rows[1]["city"] == "臺中市"
