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
        ind.setdefault("schedule", "monthly")
        if ind["schedule"] not in SCHEDULES:
            raise SystemExit(f"{key} 的 schedule 只能是 {'、'.join(SCHEDULES)}，不是 {ind['schedule']}")
        ind["key"] = key
    return cfg


# 各產業完整抓取的頻率。weekly：每週（週一排程）；monthly：每月 2 日；quarterly：1、4、7、10 月的月排程；
# manual：排程不抓，只能手動 --only。商工登記的「每週異動」（weekly 指令）不受這個設定影響。
SCHEDULES = ("weekly", "monthly", "quarterly", "manual")
QUARTER_MONTHS = (1, 4, 7, 10)


def due_industries(cfg: dict, run: str, month: int) -> list[str]:
    """排程這一輪（run＝weekly 或 monthly）要完整抓取的產業。月排程會一併抓 weekly 的產業。"""
    out = []
    for key, ind in enabled_industries(cfg).items():
        sch = ind.get("schedule", "monthly")
        if run == "weekly":
            ok = sch == "weekly"
        elif run == "monthly":
            ok = sch in ("weekly", "monthly") or (sch == "quarterly" and month in QUARTER_MONTHS)
        else:
            raise ValueError(f"run 只能是 weekly 或 monthly：{run}")
        if ok:
            out.append(key)
    return out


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
