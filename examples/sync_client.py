"""外部系統線上更新：參考實作（只用 Python 標準函式庫，資料存 SQLite）。

用法：
    python examples/sync_client.py --db my.db --roles appraiser,architect --cities 臺北市,新北市
    python examples/sync_client.py --db my.db                       # 全部產業、全部縣市

流程（對應 docs/外部系統線上更新手冊.md 第四節）：
1. 讀 v1/sync/index.json，選出要訂閱的「產業 × 縣市」切片。
2. 切片 hash 跟上次一樣 → 整片跳過。
3. 不一樣 → 下載切片，逐筆：
   a. 找本地對應資料：名錄ID → 統編 → 證書字號 → 正規化名稱＋縣市
   b. fingerprint 一樣 → 不動；不一樣 → 更新；找不到 → 新增
   c. 記下這筆屬於哪些切片（一家公司可能同時是實施者和都更規劃）
4. 已訂閱切片中都不再出現的 → 標為下架（不刪除）。
5. 存下各切片 hash，下次比對。

其他語言（PHP、C#、JS）照同樣步驟實作即可；資料表欄位可依自己的系統調整。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import urllib.request
from datetime import datetime, timezone
from typing import Callable

DEFAULT_BASE = "https://chienfu168.github.io/ur-directory/"

SCHEMA = """
CREATE TABLE IF NOT EXISTS partners (
  local_id    INTEGER PRIMARY KEY,
  urdir_id    TEXT UNIQUE,          -- 名錄ID；人工建立、尚未對上的資料為 NULL
  name        TEXT NOT NULL,
  name_key    TEXT,
  city        TEXT,
  tax_id      TEXT,
  license_nos TEXT,                 -- JSON 陣列
  fingerprint TEXT,
  data        TEXT,                 -- 名錄提供的內容（JSON）；人工欄位請放別的欄位，同步不會碰
  status      TEXT NOT NULL DEFAULT 'active',   -- active / removed
  synced_at   TEXT
);
CREATE TABLE IF NOT EXISTS memberships (
  urdir_id TEXT NOT NULL, role TEXT NOT NULL, city TEXT NOT NULL,
  PRIMARY KEY (urdir_id, role, city)
);
CREATE TABLE IF NOT EXISTS slices (
  role TEXT NOT NULL, city TEXT NOT NULL, hash TEXT, synced_at TEXT,
  PRIMARY KEY (role, city)
);
CREATE INDEX IF NOT EXISTS ix_partners_tax ON partners(tax_id);
CREATE INDEX IF NOT EXISTS ix_partners_name ON partners(name_key, city);
"""


def http_fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "urdir-sync-client"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def name_key(name: str) -> str:
    """跟名錄的 match.name_key 同規則：台→臺、全形括號→半形、去掉所有空白。"""
    s = (name or "").replace("台", "臺").replace("（", "(").replace("）", ")")
    return "".join(s.replace("　", " ").split())


def find_local(db: sqlite3.Connection, rec: dict) -> tuple[sqlite3.Row | None, str]:
    """依序用名錄ID、統編、證書字號、名稱＋縣市找本地資料。回傳 (資料列, 用哪個鍵對上的)。"""
    m = rec["match"]
    row = db.execute("SELECT * FROM partners WHERE urdir_id=?", (rec["id"],)).fetchone()
    if row:
        return row, "id"
    # 以下只對「還沒綁名錄ID」的本地資料，避免把兩個不同的名錄對象併成一筆
    if m.get("tax_id"):
        row = db.execute("SELECT * FROM partners WHERE urdir_id IS NULL AND tax_id=?", (m["tax_id"],)).fetchone()
        if row:
            return row, "tax_id"
    for lic in m.get("license_nos") or []:
        row = db.execute("SELECT * FROM partners WHERE urdir_id IS NULL AND license_nos LIKE ?",
                         (f'%"{lic}"%',)).fetchone()
        if row:
            return row, "license_no"
    rows = db.execute("SELECT * FROM partners WHERE urdir_id IS NULL AND name_key=? "
                      "AND (REPLACE(city,'台','臺')=? OR city IS NULL)",
                      (m["name_key"], m.get("city"))).fetchall()
    if len(rows) == 1:  # 同名多筆就不猜，當新資料
        return rows[0], "name_key+city"
    return None, ""


def upsert(db: sqlite3.Connection, rec: dict, now: str, stats: dict) -> None:
    e, m = rec["entity"], rec["match"]
    payload = json.dumps({"entity": e, "partner": rec.get("partner")}, ensure_ascii=False)
    cols = dict(urdir_id=rec["id"], name=e["name"], name_key=m["name_key"], city=m.get("city"),
                tax_id=m.get("tax_id"), license_nos=json.dumps(m.get("license_nos") or [], ensure_ascii=False),
                fingerprint=rec["fingerprint"], data=payload, status="active", synced_at=now)
    row, how = find_local(db, rec)
    if row is None:
        db.execute(f"INSERT INTO partners ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", list(cols.values()))
        stats["added"] += 1
    elif row["fingerprint"] == rec["fingerprint"] and row["status"] == "active" and how == "id":
        stats["unchanged"] += 1
    else:
        db.execute(f"UPDATE partners SET {','.join(k + '=?' for k in cols)} WHERE local_id=?",
                   [*cols.values(), row["local_id"]])
        stats["linked" if how != "id" else "updated"] += 1


def sync(db_path: str, roles: list[str] | None = None, cities: list[str] | None = None,
         base: str = DEFAULT_BASE, fetch: Callable[[str], bytes] = http_fetch, log=print,
         max_removed_ratio: float = 0.1, hold_min: int = 20, force_removal: bool = False) -> dict:
    """同步一次。一次要下架的筆數超過「已同步筆數 × max_removed_ratio」且多於 hold_min 筆時，
    先不下架（stats["removal_held"]），其餘新增、更新照常寫入。"""
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    index = json.loads(fetch(base.rstrip("/") + "/v1/sync/index.json"))
    stats = {"slices_checked": 0, "slices_downloaded": 0, "added": 0, "updated": 0, "linked": 0,
             "unchanged": 0, "removed": 0}
    seen_in_run: set[str] = set()
    for ind in index["industries"]:
        if roles and ind["role"] not in roles:
            continue
        for sl in ind["cities"]:
            if cities and sl["city"] not in cities:
                continue
            stats["slices_checked"] += 1
            old = db.execute("SELECT hash FROM slices WHERE role=? AND city=?", (ind["role"], sl["city"])).fetchone()
            if old and old["hash"] == sl["hash"]:
                continue
            body = json.loads(fetch(sl["url"]))
            if body["data_date"] < index["data_date"] or body["hash"] != sl["hash"]:
                # CDN 還沒更新完（約 10 分鐘），整次中止，不更新 hash、不做下架，稍後重跑
                raise RuntimeError(f"{sl['url']} 尚未更新到 {index['data_date']}，請稍後重試")
            stats["slices_downloaded"] += 1
            ids = []
            with db:
                for rec in body["data"]:
                    ids.append(rec["id"])
                    if rec["id"] in seen_in_run:  # 同一家在多個切片，這次已處理過
                        continue
                    seen_in_run.add(rec["id"])
                    upsert(db, rec, now, stats)
                db.execute("DELETE FROM memberships WHERE role=? AND city=?", (ind["role"], sl["city"]))
                db.executemany("INSERT OR IGNORE INTO memberships VALUES (?,?,?)",
                               [(i, ind["role"], sl["city"]) for i in ids])
                db.execute("INSERT OR REPLACE INTO slices VALUES (?,?,?,?)", (ind["role"], sl["city"], body["hash"], now))
            log(f"{ind['label']}／{sl['city']}：{len(ids)} 筆")
    # 名錄已經沒有的切片（例如某縣市的某產業歸零）→ 清掉它的成員
    live = {(i["role"], c["city"]) for i in index["industries"] for c in i["cities"]}
    with db:
        for r in db.execute("SELECT role, city FROM slices").fetchall():
            gone = (r["role"], r["city"]) not in live
            if gone and (not roles or r["role"] in roles) and (not cities or r["city"] in cities):
                db.execute("DELETE FROM memberships WHERE role=? AND city=?", (r["role"], r["city"]))
                db.execute("DELETE FROM slices WHERE role=? AND city=?", (r["role"], r["city"]))
    # 已訂閱的切片裡都沒有了 → 下架。一次下架太多就先暫停，交給管理者確認（force_removal=True 才執行）
    gone_where = """status='active' AND urdir_id IS NOT NULL
                    AND urdir_id NOT IN (SELECT urdir_id FROM memberships)"""
    to_remove = db.execute(f"SELECT COUNT(*) FROM partners WHERE {gone_where}").fetchone()[0]
    active = db.execute("SELECT COUNT(*) FROM partners WHERE status='active' AND urdir_id IS NOT NULL").fetchone()[0]
    if to_remove > max(active * max_removed_ratio, hold_min) and not force_removal:
        stats["removal_held"] = to_remove
        log(f"⚠ 這次要下架 {to_remove} 筆（共 {active} 筆），超過 {max_removed_ratio:.0%}，已暫停；確認後加 --force-removal 重跑")
    else:
        with db:
            cur = db.execute(f"UPDATE partners SET status='removed', synced_at=? WHERE {gone_where}", (now,))
            stats["removed"] = cur.rowcount
    stats["data_date"] = index["data_date"]
    db.close()
    return stats


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="都更產業名錄：依產業 × 縣市線上更新（參考實作）")
    p.add_argument("--db", required=True, help="SQLite 檔")
    p.add_argument("--roles", help="產業（角色）代碼，逗號分隔；省略＝全部")
    p.add_argument("--cities", help="縣市，逗號分隔（用「臺」）；省略＝全部")
    p.add_argument("--base", default=DEFAULT_BASE)
    p.add_argument("--force-removal", action="store_true", help="一次下架超過 10%% 時仍執行")
    a = p.parse_args(argv)
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()] if s else None  # noqa: E731
    stats = sync(a.db, split(a.roles), split(a.cities), a.base, force_removal=a.force_removal)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
