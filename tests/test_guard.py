"""移除保護：來源變 0、大幅減少或下載失敗時沿用上次資料。"""
from urdir import config as C
from urdir import guard as G
from urdir import merge
from urdir.sources import collect

from .conftest import FakeClient, FakeGcis, fixture_bytes
from .test_pipeline import _collect, _files
from .test_sources import COMPANIES


def test_check_rules():
    g = dict(G.DEFAULT)
    assert G.check(None, 5, g) is None                      # 第一次抓
    assert G.check(100, 85, g) is None                      # 少 15%，在 20% 內
    assert "0 筆" in G.check(100, 0, g)
    assert "少 30%" in G.check(100, 70, g)
    assert G.check(100, 300, g) is None                     # 增加不擋
    assert "下限" in G.check(None, 5, g | {"min_records": 10})


def test_settings_layering():
    cfg = {"guard": {"max_drop_ratio": 0.3}}
    assert G.settings(cfg)["max_drop_ratio"] == 0.3
    assert G.settings(cfg, {"guard": {"max_drop_ratio": 0.1}}, {"guard": {"min_records": 5}}) == \
        {"max_drop_ratio": 0.1, "min_records": 5}


def _appraiser_files(cfg, override):
    files = _files(cfg)
    for s in cfg["industries"]["appraiser"]["sources"]:
        files[s["url"]] = override.get(s["name"], fixture_bytes("appraiser_tc.csv"))
    return files


def test_roster_source_kept_when_empty_or_failed(cfg, project):
    _collect(cfg, "2026-12-06")
    before = C.read_json(C.SOURCES / "appraiser.json")
    srcs = [s["name"] for s in cfg["industries"]["appraiser"]["sources"]]
    header_only = fixture_bytes("appraiser_tc.csv").split(b"\n")[0] + b"\n"
    files = _appraiser_files(cfg, {srcs[0]: header_only, srcs[1]: b"<html>busy</html>"})

    res = collect(cfg, only=["appraiser"], client=FakeClient(files), gcis=FakeGcis({}), today="2026-12-13")
    assert res["appraiser"] == len(before["records"])        # 兩個異常來源都沿用上次，總數不變
    snap = C.read_json(C.SOURCES / "appraiser.json")
    used = {s["name"]: s for s in snap["sources"]}
    assert "0 筆" in used[srcs[0]]["guard"] and used[srcs[0]]["kept_from"] == "2026-12-06"
    assert "下載失敗" in used[srcs[1]]["guard"]
    assert sorted(r["license_no"] for r in snap["records"]) == sorted(r["license_no"] for r in before["records"])
    warn = (C.CACHE / "collect-warnings.md").read_text(encoding="utf-8")
    assert srcs[0] in warn and srcs[1] in warn

    merge.run(cfg, today="2026-12-13")
    summary = (C.CACHE / "merge-summary.md").read_text(encoding="utf-8")
    assert "抓取警告" in summary and "沿用 2026-12-06" in summary


def test_single_source_drop_kept_and_force(cfg, project):
    _collect(cfg, "2026-12-06")
    url = cfg["industries"]["land_agent"]["sources"][0]["url"]
    lines = fixture_bytes("land_agent.csv").split(b"\n")
    files = _files(cfg) | {url: b"\n".join(lines[:2]) + b"\n"}  # 3 位剩 1 位

    res = collect(cfg, only=["land_agent"], client=FakeClient(files), gcis=FakeGcis(COMPANIES), today="2026-12-13")
    assert res["land_agent"] == 3                               # 沿用上次 3 位
    assert "少 67%" in C.read_json(C.SOURCES / "land_agent.json")["sources"][0]["guard"]
    assert "land_agent" in (C.CACHE / "collect-warnings.md").read_text(encoding="utf-8")

    res = collect(cfg, only=["land_agent"], client=FakeClient(files), gcis=FakeGcis(COMPANIES),
                  today="2026-12-13", force=True)
    assert res["land_agent"] == 1
    assert "guard" not in C.read_json(C.SOURCES / "land_agent.json")["sources"][0]
    assert not (C.CACHE / "collect-warnings.md").exists()      # 這次沒警告，舊檔清掉


def test_industry_level_guard_keeps_snapshot(cfg, project):
    _collect(cfg, "2026-12-06")
    url = cfg["industries"]["ur_cases"]["source"]["url"]
    header = fixture_bytes("ur_cases.csv").split(b"\n")[0] + b"\n"
    files = _files(cfg) | {url: header}
    res = collect(cfg, only=["ur_cases"], client=FakeClient(files), gcis=FakeGcis(COMPANIES), today="2026-12-13")
    assert res["ur_cases"].startswith("保護：")
    assert C.read_json(C.SOURCES / "ur_cases.json")["fetched_at"] == "2026-12-06"


def test_industry_guard_threshold_from_config(cfg, project):
    _collect(cfg, "2026-12-06")
    cfg["industries"]["land_agent"]["guard"] = {"max_drop_ratio": 0.9}
    url = cfg["industries"]["land_agent"]["sources"][0]["url"]
    lines = fixture_bytes("land_agent.csv").split(b"\n")
    files = _files(cfg) | {url: b"\n".join(lines[:2]) + b"\n"}
    res = collect(cfg, only=["land_agent"], client=FakeClient(files), gcis=FakeGcis(COMPANIES), today="2026-12-13")
    assert res["land_agent"] == 1
