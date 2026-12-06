"""讀取 config/industries.yaml 與專案路徑。"""
from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

ROOT = Path(os.environ.get("URDIR_ROOT", Path(__file__).resolve().parent.parent))
CONFIG_PATH = ROOT / "config" / "industries.yaml"
DATA = ROOT / "data"
SOURCES = DATA / "sources"
CHANGES = DATA / "changes"
SCHEMAS = ROOT / "schemas"
SITE = ROOT / "site"
CACHE = ROOT / ".cache"


def load_config(path: Path | None = None) -> dict:
    with open(path or CONFIG_PATH, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    for key, ind in cfg.get("industries", {}).items():
        ind.setdefault("enabled", True)
        ind["key"] = key
    return cfg


def enabled_industries(cfg: dict, only: list[str] | None = None) -> dict:
    out = {}
    for key, ind in cfg["industries"].items():
        if only:
            if key in only:
                out[key] = ind
        elif ind.get("enabled", True):
            out[key] = ind
    if only:
        missing = set(only) - set(out)
        if missing:
            raise SystemExit(f"config 沒有這些產業：{', '.join(sorted(missing))}")
    return out


def write_json(path: Path, obj, pretty: bool = True) -> None:
    """一律 LF、UTF-8、不轉義中文。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=2 if pretty else None,
                      separators=None if pretty else (",", ":"), sort_keys=False)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
