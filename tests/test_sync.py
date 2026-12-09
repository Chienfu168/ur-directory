"""v1/sync/ 同步檔與 examples/sync_client.py 參考實作。"""
import importlib.util
import json
import sqlite3
from datetime import datetime, timezone
from urllib.parse import unquote

from urdir import config as C
from urdir import merge, site

from .conftest import REPO
from .test_pipeline import _collect


def _client():
    spec = importlib.util.spec_from_file_location("sync_client", REPO / "examples" / "sync_client.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build(cfg, today):
    merge.run(cfg, today=today)
    return site.build(cfg, now=datetime.fromisoformat(today).replace(tzinfo=timezone.utc))


def _fetcher(cfg, out, log):
    base = cfg["publish"]["base_url"].rstrip("/") + "/"

    def fetch(url):
        log.append(url)
        return (out / unquote(url[len(base):])).read_bytes()
    return base, fetch


def _rows(db):
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    rows = {r["urdir_id"] or f"local-{r['local_id']}": dict(r) for r in con.execute("SELECT * FROM partners")}
    con.close()
    return rows


def test_sync_files_are_sliced_and_stable(cfg, project):
    _collect(cfg, "2026-12-06")
    out = _build(cfg, "2026-12-06")
    idx = json.loads((out / "v1" / "sync" / "index.json").read_text(encoding="utf-8"))
    roles = {i["role"]: i for i in idx["industries"]}
    assert "implementer" in roles and "land_agent" in roles
    assert roles["appraiser"]["partner_category"] == "估價師"
    assert roles["appraiser"]["since"] == "2026-12-06" and roles["appraiser"]["deprecated"] is False
    ents = C.read_jsonl(C.DATA / "entities.jsonl")
    for role, ind in roles.items():
        assert ind["count"] == sum(1 for e in ents if role in e["roles"])
    sl = json.loads((out / "v1" / "sync" / "implementer" / "臺北市.json").read_text(encoding="utf-8"))
    rec = next(r for r in sl["data"] if r["id"] == "co-11111111")
    assert rec["match"]["tax_id"] == "11111111"
    assert rec["partner"]["分類"] == "實施者" and rec["partner"]["名錄ID"] == "co-11111111"
    assert rec["partner"]["核對日"] == rec["updated_at"]

    # 資料沒變、只是隔週重建：hash 與 fingerprint 都不變
    before = {(i["role"], c["city"]): c["hash"] for i in idx["industries"] for c in i["cities"]}
    out = _build(cfg, "2026-12-13")
    idx2 = json.loads((out / "v1" / "sync" / "index.json").read_text(encoding="utf-8"))
    assert {(i["role"], c["city"]): c["hash"] for i in idx2["industries"] for c in i["cities"]} == before
    index = json.loads((out / "v1" / "index.json").read_text(encoding="utf-8"))
    assert index["files"]["sync"].endswith("/v1/sync/index.json")


def test_reference_client_incremental_sync(cfg, project, tmp_path):
    client = _client()
    _collect(cfg, "2026-12-06")
    out = _build(cfg, "2026-12-06")
    log = []
    base, fetch = _fetcher(cfg, out, log)
    db = str(tmp_path / "local.db")

    # 外部系統原本就有一筆人工建立的資料（只有統編、沒有名錄ID）→ 應該被綁上而不是重複新增
    con = sqlite3.connect(db)
    con.executescript(client.SCHEMA)
    con.execute("INSERT INTO partners (name, tax_id, city) VALUES ('旺群建設', '11111111', '台北市')")
    con.commit()
    con.close()

    s = client.sync(db, base=base, fetch=fetch, log=lambda *_: None)
    assert s["linked"] == 1 and s["removed"] == 0
    rows = _rows(db)
    assert sum(1 for r in rows.values() if r["tax_id"] == "11111111") == 1
    assert rows["co-11111111"]["status"] == "active"
    total = len(rows)

    # 再跑一次：所有切片 hash 相同，只讀 index
    log.clear()
    s = client.sync(db, base=base, fetch=fetch, log=lambda *_: None)
    assert s["slices_downloaded"] == 0 and len(log) == 1

    # 名錄異動：移除一位地政士、御福搬到新北
    snap = C.read_json(C.SOURCES / "land_agent.json")
    snap["records"] = [r for r in snap["records"] if r["person"] != "林伯樹"]
    C.write_json(C.SOURCES / "land_agent.json", snap)
    snap = C.read_json(C.SOURCES / "ur_company.json")
    snap["companies"]["00113850"]["address"] = "新北市板橋區文化路1號"
    C.write_json(C.SOURCES / "ur_company.json", snap)
    out = _build(cfg, "2026-12-20")

    log.clear()
    s = client.sync(db, base=base, fetch=fetch, log=lambda *_: None)
    rows = _rows(db)
    assert len(rows) == total  # 沒有重複新增
    removed = [r["name"] for r in rows.values() if r["status"] == "removed"]
    assert removed == ["林伯樹地政士事務所"]
    yf = json.loads(rows["co-00113850"]["data"])["entity"]
    assert yf["city"] == "新北市" and rows["co-00113850"]["status"] == "active"
    assert 1 < s["slices_downloaded"] < s["slices_checked"]  # 只下載有變的切片


def test_reference_client_city_and_role_filter(cfg, project, tmp_path):
    client = _client()
    _collect(cfg, "2026-12-06")
    out = _build(cfg, "2026-12-06")
    base, fetch = _fetcher(cfg, out, [])
    db = str(tmp_path / "tp.db")
    client.sync(db, roles=["ur_named", "ur_registered"], cities=["臺北市"], base=base, fetch=fetch, log=lambda *_: None)
    rows = _rows(db)
    assert rows and all(json.loads(r["data"])["entity"]["city"] == "臺北市" for r in rows.values())
    assert "co-00113850" in rows

    # 御福搬到新北：對只訂閱臺北市的系統來說等於下架
    snap = C.read_json(C.SOURCES / "ur_company.json")
    snap["companies"]["00113850"]["address"] = "新北市板橋區文化路1號"
    C.write_json(C.SOURCES / "ur_company.json", snap)
    out = _build(cfg, "2026-12-20")
    # 一次下架比例過高 → 先暫停（測試資料少，把門檻調到 0 筆起算）
    s = client.sync(db, roles=["ur_named", "ur_registered"], cities=["臺北市"], base=base, fetch=fetch,
                    log=lambda *_: None, hold_min=0)
    assert s["removal_held"] == 1 and _rows(db)["co-00113850"]["status"] == "active"
    s = client.sync(db, roles=["ur_named", "ur_registered"], cities=["臺北市"], base=base, fetch=fetch,
                    log=lambda *_: None, hold_min=0, force_removal=True)
    assert s["removed"] == 1 and _rows(db)["co-00113850"]["status"] == "removed"
