"""以 JSON Schema 檢查 data/ 的資料，並做基本一致性檢查"""
from __future__ import annotations

import json

from jsonschema import Draft202012Validator

from . import common as C


def validate(limit: int = 20) -> list[str]:
    errors = []
    for fname, schema_name in (("entities.jsonl", "entity"), ("cases.jsonl", "case")):
        schema = json.loads((C.SCHEMAS / f"{schema_name}.schema.json").read_text("utf-8"))
        v = Draft202012Validator(schema)
        ids = set()
        for i, row in enumerate(C.read_jsonl(C.DATA / fname), 1):
            for err in v.iter_errors(row):
                path = "/".join(str(p) for p in err.absolute_path)
                errors.append(f"{fname}:{i} {row.get('id')} {path}: {err.message[:160]}")
            if row.get("id") in ids:
                errors.append(f"{fname}:{i} ID 重複：{row.get('id')}")
            ids.add(row.get("id"))
            if len(errors) >= limit:
                return errors
    return errors
