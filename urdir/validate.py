"""用 schemas/ 檢查 data/ 與 site/ 的輸出。"""
from __future__ import annotations

import logging
from pathlib import Path

from jsonschema import Draft202012Validator

from . import config as C

log = logging.getLogger(__name__)


def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(C.read_json(C.SCHEMAS / f"{name}.schema.json"))


def check_rows(name: str, rows: list[dict], label: str, max_errors: int = 20) -> list[str]:
    v = _validator(name)
    errors = []
    seen = set()
    for i, row in enumerate(rows):
        rid = row.get("id")
        if rid in seen:
            errors.append(f"{label} 第 {i + 1} 筆 id 重複：{rid}")
        seen.add(rid)
        for e in v.iter_errors(row):
            path = "/".join(str(p) for p in e.absolute_path)
            errors.append(f"{label} {rid}：{path} {e.message}")
            if len(errors) >= max_errors:
                return errors
    return errors


def run(site: Path | None = None) -> list[str]:
    errors = []
    ents = C.read_jsonl(C.DATA / "entities.jsonl")
    cases = C.read_jsonl(C.DATA / "cases.jsonl")
    errors += check_rows("entity", ents, "entities")
    errors += check_rows("case", cases, "cases")
    ids = {e["id"] for e in ents}
    for c in cases:
        for i in c["implementer_ids"]:
            if i not in ids:
                errors.append(f"案件 {c['id']} 的實施者 {i} 不在對象中")
                break
    cv = _validator("changes")
    for p in sorted(C.CHANGES.glob("*.json")):
        if p.name == "index.json":
            continue
        for e in cv.iter_errors(C.read_json(p)):
            errors.append(f"{p.name}：{e.message}")
    if site and (site / "v1" / "index.json").exists():
        for e in _validator("index").iter_errors(C.read_json(site / "v1" / "index.json")):
            errors.append(f"site/v1/index.json：{e.message}")
    log.info("檢查 %d 個對象、%d 件案件：%s", len(ents), len(cases), "通過" if not errors else f"{len(errors)} 個錯誤")
    return errors
