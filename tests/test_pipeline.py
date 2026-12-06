import json

import pytest

from urdir import common as C
from urdir.merge import MassRemoval, merge
from urdir.pipeline import collect, weekly
from urdir.site import build
from urdir.validate import validate


def entities():
    return {e["id"]: e for e in C.read_jsonl(C.DATA / "entities.jsonl")}


def test_full_run(world):
    summary = collect()
    assert summary["ur_implementer"] == 5
    assert summary["land_agent"] == 2          # 林伯樹在全國檔與臺北市檔各一筆 → 合併
    result = merge()
    assert result["added"] == result["entities"]
    assert validate() == []

    es = entities()
    # 實施者：名稱沒有「都更」的建設公司靠案件資料找到，並帶統編與實績
    wq = es["co-12345678"]
    assert wq["name"] == "旺群建設股份有限公司"
    assert wq["stats"]["case_count"] == 2
    assert wq["stats"]["case_cities"] == {"新北市": 1, "臺北市": 1}
    assert wq["stats"]["last_approved"] == "2025-08-08"
    assert {r["role"] for r in wq["roles"]} == {"ur_implementer"}

    # 同一家公司同時是實施者與名稱命中的都更公司 → 一個對象、兩個角色
    hs = es["co-00224080"]
    assert {r["role"] for r in hs["roles"]} == {"ur_implementer", "ur_company"}

    # 都市更新會、公部門、查無同名公司：org- ID
    orgs = [e for e in es.values() if e["id"].startswith("org-")]
    assert {e["kind"] for e in orgs} == {"association", "government", "other"}
    assert any("查無同名公司" in (r.get("detail") or "") for e in orgs for r in e["roles"])

    # 地政士：全國檔＋臺北市檔合併，電話來自市檔、公會來自全國檔，並記錄來源
    lin = next(e for e in es.values() if e["name"] == "林伯樹地政士事務所")
    assert lin["phone"] == "(02)2555-0000"  # 全國檔只有傳真（Fax 不當電話），電話由市檔補
    assert lin["provenance"]["phone"] == "dgt:134674"
    assert lin["provenance"]["address"] == "dgt:25111"
    assert lin["roles"][0]["guild"] == "社團法人台北市地政士公會"
    assert set(lin["sources"]) == {"dgt:25111", "dgt:134674"}

    # 建築師舊縣名正規化
    arch = next(e for e in es.values() if e["name"] == "全力建築師事務所")
    assert (arch["city"], arch["district"]) == ("新北市", "三重區")

    # 估價師：BIG5 檔、表頭前有標題列、JSON 檔都能讀
    names = {e["name"] for e in es.values()}
    assert {"信義不動產估價師聯合事務所", "大文估價師事務所"} <= names

    # 案件都對到實施者
    cases = C.read_jsonl(C.DATA / "cases.jsonl")
    assert len(cases) == 6
    assert all(c["implementer_id"] in es for c in cases)

    # 統計檔被排除、XLS 資料集報告原因
    report = json.loads((C.DATA / "meta.json").read_text("utf-8"))["datasets"]
    assert not any(d["dataset"] == "99999" for d in report)
    assert any(d["dataset"] == "55555" and "CSV" in d["result"] for d in report)


def test_merge_is_idempotent_and_tracks_changes(world, monkeypatch):
    collect()
    merge()
    first = entities()
    monkeypatch.setattr(C, "TODAY", "2026-12-13")
    r = merge()
    assert (r["added"], r["updated"], r["removed"]) == (0, 0, 0)
    assert entities() == first                       # 內容沒變 → updated 日期不動
    assert not (C.DATA / "changes" / "2026-12-13.json").exists()


def test_weekly_incremental(world, monkeypatch):
    collect()
    merge()
    # 週間：新加入建設新增 H701080；都更退場拿掉營業項目
    world.items["11112222"] = ["H701010", "H701080"]
    world.items["33334444"] = ["H701010"]
    world.changes["1151203"] = ["11112222", "33334444"]
    monkeypatch.setattr(C, "TODAY", "2026-12-07")
    s = weekly(days=7)
    assert s["changed_companies"] == 2
    assert s["ur_company"]["added"] == 1
    r = merge()
    es = entities()
    assert "co-11112222" in es
    assert es["co-11112222"]["roles"][0]["basis"] == "business_code"
    # 都更退場：名稱仍含「都更」，依設定名稱命中仍收錄，但細分類改為未登記營業項目
    assert es["co-33334444"]["roles"][0]["basis"] == "name"
    changes = json.loads((C.DATA / "changes" / "2026-12-07.json").read_text("utf-8"))
    assert "co-11112222" in changes["added"]
    assert "co-33334444" in changes["updated"]
    assert r["added"] == 1


def test_mass_removal_guard(world, monkeypatch):
    collect()
    merge()
    for f in C.SOURCES.glob("land_agent.jsonl"):
        f.write_text("", "utf-8")
    (C.SOURCES / "architect.jsonl").write_text("", "utf-8")
    (C.SOURCES / "appraiser.jsonl").write_text("", "utf-8")
    with pytest.raises(MassRemoval):
        merge()
    assert len(entities()) > 0                        # 資料未寫入
    merge(allow_mass_removal=True)


def test_source_outage_keeps_old_data(world, monkeypatch):
    collect()
    monkeypatch.setattr(C, "REFRESH", True)
    before = (C.SOURCES / "architect.jsonl").read_text("utf-8")
    from tests.conftest import METAS
    saved = METAS.pop("9517")
    try:
        s = collect(only=["architect"])
    finally:
        METAS["9517"] = saved
    assert "保留舊資料" in str(s["architect"])
    assert (C.SOURCES / "architect.jsonl").read_text("utf-8") == before


def test_build_site(world):
    collect()
    merge()
    out = build("https://chienfu168.github.io/ur-directory")
    v1 = C.SITE / "v1"
    index = json.loads((v1 / "index.json").read_text("utf-8"))
    assert index["entity_count"] == out["entities"]
    assert index["files"]["by_city"]["臺北市"].endswith("/v1/by-city/%E8%87%BA%E5%8C%97%E5%B8%82.json")
    assert (v1 / "by-city" / "臺北市.json").exists()
    assert (v1 / "by-role" / "land_agent.json").exists()
    assert (v1 / "schemas" / "entity.schema.json").exists()
    assert json.loads((v1 / "changes" / "index.json").read_text("utf-8"))[0]["date"] == "2026-12-06"
    assert (C.SITE / "downloads" / "ur-directory.xlsx").stat().st_size > 0
    assert "都更產業名錄 API" in (C.SITE / "index.html").read_text("utf-8")
