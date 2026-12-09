"""collect → merge → validate → build-site 全流程（模擬資料）。"""
import json
from datetime import datetime, timezone

from urdir import config as C
from urdir import merge, site, validate
from urdir.sources import collect

from .conftest import FakeClient, FakeGcis, fixture_bytes
from .test_sources import COMPANIES


def _files(cfg):
    ind = cfg["industries"]
    files = {
        ind["ur_cases"]["source"]["url"]: fixture_bytes("ur_cases.csv"),
        ind["land_agent"]["sources"][0]["url"]: fixture_bytes("land_agent.csv"),
        ind["architect"]["sources"][0]["url"]: fixture_bytes("architect.csv", "cp950"),
        ind["broker"]["sources"][0]["url"]: fixture_bytes("broker.csv"),
    }
    header_only = fixture_bytes("gcis_e.csv").split(b"\n")[0] + b"\n"
    for i, src in enumerate(ind["contractor"]["sources"]):
        files[src["url"]] = fixture_bytes("gcis_e.csv") if i == 0 else header_only
    for s in ind["appraiser"]["sources"]:
        files[s["url"]] = fixture_bytes("appraiser_tc.csv") if s["name"].startswith("臺中市") else b""
    return files


def _collect(cfg, today):
    for s in cfg["industries"]["appraiser"]["sources"]:
        s["columns"] = cfg["industries"]["appraiser"]["sources"][1]["columns"]
    files = _files(cfg)
    for s in cfg["industries"]["appraiser"]["sources"]:
        files[s["url"]] = fixture_bytes("appraiser_tc.csv")
    return collect(cfg, client=FakeClient(files), gcis=FakeGcis(COMPANIES), today=today)


def office_like(ents):
    return next(e for e in ents.values() if e["name"] == "力文聯合事務所")


def test_full_pipeline(cfg, project):
    res = _collect(cfg, "2026-12-06")
    assert all(isinstance(v, int) for v in res.values()), res

    s = merge.run(cfg, today="2026-12-06")
    ents = {e["id"]: e for e in C.read_jsonl(C.DATA / "entities.jsonl")}
    assert s["added"] == len(ents) and s["removed"] == 0

    # 旺群：實施者（2 案）且以統編合併
    wq = ents["co-11111111"]
    assert wq["roles"] == ["broker", "contractor", "implementer"]  # 經紀業、建築工程業都用統編併進同一家公司
    assert wq["company"]["representative"] == "王小明"
    assert wq["stats"]["cases_approved"] == 2
    assert wq["stats"]["case_cities"] == {"新北市": 1, "臺北市": 1}
    # 御福：登記都更業＋名稱含都更
    assert ents["co-00113850"]["roles"] == ["ur_named", "ur_registered"]
    # 都市更新會、政府
    kinds = {e["name"]: e["kind"] for e in ents.values()}
    assert kinds["臺南市政府"] == "government"
    assert any(k == "association" for k in kinds.values())
    # 共同執業事務所合併兩位地政士
    # 經紀業：同統編兩張備查併一筆、商號也用統編、沒統編的才當事務所
    jia = ents["co-12345670"]
    assert jia["kind"] == "company" and jia["roles"] == ["broker"] and jia["tax_id"] == "12345670"
    assert jia["city"] == "臺北市" and jia["district"] == "大安區"
    # 兩筆備查的 extra 合併：先出現的值優先、後面那筆補上第一筆沒有的加盟品牌
    assert jia["extra"] == {"broker": {"franchise": "某加盟總部", "org_type": "公司", "representative": "林甲山",
                                       "services": "仲介"}}
    assert "extra" not in office_like(ents)  # 沒有產業特有欄位的對象不帶 extra 鍵
    assert ents["co-23456781"]["name"] == "乙水不動產仲介經紀商"
    # 建築工程業：只收主要行業 4100 且核准設立；裝修為主、已解散的不收
    jm = ents["co-44445555"]
    assert jm["roles"] == ["contractor"] and jm["extra"] == {"contractor": {"capital": "30000000"}}
    assert "co-55556666" not in ents and "co-66667777" not in ents
    bing = next(e for e in ents.values() if e["name"] == "丙川不動產經紀社")
    assert bing["kind"] == "office" and bing["tax_id"] is None
    office = next(e for e in ents.values() if e["name"] == "力文聯合事務所")
    assert [p["name"] for p in office["people"]] == ["張玉霞", "簡清洲"]

    cases = C.read_jsonl(C.DATA / "cases.jsonl")
    assert all(i in ents for c in cases for i in c["implementer_ids"])
    assert (C.CHANGES / "2026-12-06.json").exists()
    assert "資料更新 2026-12-06" in (project / ".cache" / "merge-summary.md").read_text(encoding="utf-8")

    out = site.build(cfg, now=datetime(2026, 12, 6, tzinfo=timezone.utc))
    assert validate.run(site=out) == []
    index = json.loads((out / "v1" / "index.json").read_text(encoding="utf-8"))
    assert index["counts"]["entities"] == len(ents)
    assert index["roles"]["implementer"]["count"] == 4
    assert index["roles"]["broker"]["count"] == 4
    sync = json.loads((out / "v1" / "sync" / "index.json").read_text(encoding="utf-8"))
    broker = next(x for x in sync["industries"] if x["role"] == "broker")
    assert broker["partner_category"] == "不動產經紀" and broker["since"]
    tp = json.loads((out / "v1" / "sync" / "broker" / "臺北市.json").read_text(encoding="utf-8"))
    jia = next(r for r in tp["data"] if r["id"] == "co-12345670")
    assert jia["match"]["tax_id"] == "12345670" and "統一編號 12345670" in jia["partner"]["簡介"]
    assert jia["partner"]["標語"] == "不動產經紀業（仲介）"
    assert "負責人 林甲山。" in jia["partner"]["簡介"] and "加盟品牌：某加盟總部。" in jia["partner"]["簡介"]
    # 旺群主角色是實施者：標語、簡介不套經紀業範本
    wq_row = next(r for r in tp["data"] if r["id"] == "co-11111111")
    assert wq_row["partner"]["標語"].startswith("都更實施者") and "負責人" not in wq_row["partner"]["簡介"]
    assert index["files"]["entities"].endswith("/v1/entities.json")
    assert (out / "v1" / "by-city" / "臺北市.json").exists()
    assert (out / "v1" / "by-role" / "land_agent.json").exists()
    assert (out / "downloads" / "ur-directory.xlsx").stat().st_size > 0
    assert (out / "downloads" / "ur-directory.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    assert index["attribution"]["sources"]


def test_merge_is_idempotent_and_detects_changes(cfg, project):
    _collect(cfg, "2026-12-06")
    merge.run(cfg, today="2026-12-06")
    first = C.read_jsonl(C.DATA / "entities.jsonl")

    s = merge.run(cfg, today="2026-12-13")
    assert s["changed"] is False
    assert C.read_jsonl(C.DATA / "entities.jsonl") == first
    assert not (C.CHANGES / "2026-12-13.json").exists()

    # 移除一位地政士、改一家公司地址
    snap = C.read_json(C.SOURCES / "land_agent.json")
    snap["records"] = [r for r in snap["records"] if r["person"] != "林伯樹"]
    C.write_json(C.SOURCES / "land_agent.json", snap)
    snap = C.read_json(C.SOURCES / "ur_company.json")
    snap["companies"]["00113850"]["address"] = "新北市板橋區文化路1號"
    C.write_json(C.SOURCES / "ur_company.json", snap)

    s = merge.run(cfg, today="2026-12-20")
    ch = C.read_json(C.CHANGES / "2026-12-20.json")
    assert [r["name"] for r in ch["removed"]] == ["林伯樹地政士事務所"]
    mod = {m["id"]: m["fields"] for m in ch["modified"]}
    assert set(mod["co-00113850"]) == {"address", "city", "district"}
    ents = {e["id"]: e for e in C.read_jsonl(C.DATA / "entities.jsonl")}
    assert ents["co-00113850"]["updated_at"] == "2026-12-20"
    assert ents["co-11111111"]["updated_at"] == "2026-12-06"


def test_failed_source_does_not_stop_others(cfg, project):
    files = _files(cfg)
    del files[cfg["industries"]["architect"]["sources"][0]["url"]]

    class Flaky(FakeClient):
        def get_bytes(self, url, params=None):
            if url not in self.files:
                raise RuntimeError("連線逾時")
            return super().get_bytes(url, params)

    res = collect(cfg, only=["architect", "land_agent"], client=Flaky(files), gcis=FakeGcis({}), today="2026-12-06")
    assert isinstance(res["architect"], str) and res["land_agent"] == 3
    assert not (C.SOURCES / "architect.json").exists()


def test_same_day_changes_accumulate():
    from urdir.merge import combine_changes
    first = {"date": "2026-12-09", "previous_count": 10, "count": 12,
             "added": [{"id": "a", "name": "?丞", "roles": ["broker"]}, {"id": "b", "name": "乙", "roles": ["broker"]}],
             "modified": [{"id": "m", "name": "甲", "fields": ["phone"]}],
             "removed": [{"id": "r", "name": "丙", "roles": ["land_agent"]}]}
    second = {"date": "2026-12-09", "previous_count": 12, "count": 12,
              "added": [{"id": "r", "name": "丙", "roles": ["land_agent"]}],
              "modified": [{"id": "a", "name": "滙丞", "fields": ["name"]}, {"id": "m", "name": "甲", "fields": ["extra"]}],
              "removed": [{"id": "b", "name": "乙", "roles": ["broker"]}]}
    c = combine_changes(first, second)
    assert c["previous_count"] == 10 and c["count"] == 12
    assert c["added"] == [{"id": "a", "name": "滙丞", "roles": ["broker"]}]      # 仍是新增、名稱用最新
    assert {x["id"]: x["fields"] for x in c["modified"]} == {"m": ["extra", "phone"], "r": []}
    assert c["removed"] == []                                                   # b 當天加又移除；r 又回來


def test_merge_twice_same_day_keeps_first_changes(cfg, project):
    _collect(cfg, "2026-12-06")
    merge.run(cfg, today="2026-12-06")
    snap = C.read_json(C.SOURCES / "land_agent.json")
    snap["records"][0]["phone"] = "02-0000-0000"
    C.write_json(C.SOURCES / "land_agent.json", snap)
    merge.run(cfg, today="2026-12-06")
    ch = C.read_json(C.CHANGES / "2026-12-06.json")
    assert ch["previous_count"] == 0 and len(ch["added"]) == ch["count"]       # 第一次的新增沒被蓋掉
    assert ch["modified"] == []                                                # 當天新增後又改 → 仍算新增
