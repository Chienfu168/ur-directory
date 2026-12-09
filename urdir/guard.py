"""移除保護：來源筆數突然變 0 或大幅減少時，不覆蓋上次的資料。

為什麼需要：外部系統依同步切片做下架（docs/外部系統線上更新手冊.md 第七節）。
政府來源偶爾回傳空檔、改了欄位或只給一半資料，若直接合併，會讓所有串接系統一次下架上千筆。

設定（config/industries.yaml）：
    guard:                      # 全域預設
      max_drop_ratio: 0.2       # 比上次少超過 20% 視為異常
    industries:
      land_agent:
        guard: {min_records: 8000, max_drop_ratio: 0.1}   # 產業層級（覆蓋全域）
        sources:
          - name: …
            guard: {max_drop_ratio: 0.5}                  # 單一來源（覆蓋產業）

觸發時：
- 名冊（roster）的單一來源：沿用上次快照中該來源的紀錄，其他來源照常更新。
- 整個產業：保留上次快照不覆蓋。
- 兩者都寫進 .cache/collect-warnings.md（weekly 寫 weekly-warnings.md），資料 PR 內文會顯示。
- 確認是真的大量減少時，用 `python -m urdir collect --force` 略過保護。
"""
from __future__ import annotations

DEFAULT = {"max_drop_ratio": 0.2, "min_records": 0}


class GuardTripped(Exception):
    pass


def settings(cfg: dict, *layers: dict | None) -> dict:
    g = dict(DEFAULT) | (cfg.get("guard") or {})
    for layer in layers:
        if layer and layer.get("guard"):
            g |= layer["guard"]
    return g


def check(prev: int | None, new: int, g: dict) -> str | None:
    """回傳觸發原因；正常回 None。prev 為 None 表示第一次抓，只檢查 min_records。"""
    if new < int(g.get("min_records") or 0):
        return f"只有 {new} 筆，低於下限 {g['min_records']}"
    if not prev:
        return None
    if new == 0:
        return f"回傳 0 筆（上次 {prev} 筆）"
    drop = (prev - new) / prev
    if drop > float(g.get("max_drop_ratio", DEFAULT["max_drop_ratio"])):
        return f"{new} 筆，比上次 {prev} 筆少 {drop:.0%}（上限 {float(g['max_drop_ratio']):.0%}）"
    return None


def snapshot_count(snap: dict | None) -> int | None:
    if not snap:
        return None
    for k in ("records", "cases", "companies"):
        if k in snap:
            return len(snap[k])
    return None


def apply_roster(cfg: dict, ind: dict, body: dict, prev: dict | None, force: bool = False) -> list[str]:
    """名冊逐來源檢查；下載失敗或異常的來源改用上次的紀錄。直接修改 body，回傳警告。

    force 只略過筆數檢查；下載失敗的來源一律沿用上次（沒有上次就是 0 筆並警告）。"""
    prev = prev or {}
    prev_counts = {s["name"]: s.get("count") for s in prev.get("sources", [])}
    src_cfg = {s["name"]: s for s in ind.get("sources", [])}
    warnings = []
    for used in body["sources"]:
        name = used["name"]
        if used.get("error"):
            reason = f"下載失敗（{used.pop('error')}）"
        elif force:
            continue
        else:
            reason = check(prev_counts.get(name), used["count"], settings(cfg, ind, src_cfg.get(name)))
        if not reason:
            continue
        kept = [r for r in prev.get("records", []) if r.get("source") == name]
        body["records"] = [r for r in body["records"] if r.get("source") != name] + kept
        used.update(count=len(kept), guard=reason, kept_from=prev.get("fetched_at"))
        warnings.append(f"{name}：{reason}，沿用 {prev.get('fetched_at')} 的 {len(kept)} 筆")
    if warnings:
        body["records"].sort(key=lambda r: (r["source"], r["office"] or "", r["person"] or "", r["license_no"] or ""))
    return warnings
