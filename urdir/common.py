"""共用工具：HTTP、快取、路徑、臺灣地址與日期正規化"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(os.environ.get("URDIR_ROOT", Path(__file__).resolve().parent.parent))
CONFIG = ROOT / "config" / "industries.yaml"
DATA = ROOT / "data"
SOURCES = DATA / "sources"
CACHE = Path(os.environ.get("URDIR_CACHE", ROOT / ".cache"))
SITE = ROOT / "site"
SCHEMAS = ROOT / "schemas"

TODAY = os.environ.get("URDIR_TODAY") or date.today().isoformat()

CITIES = ["臺北市", "新北市", "桃園市", "臺中市", "臺南市", "高雄市", "基隆市", "新竹市",
          "嘉義市", "新竹縣", "苗栗縣", "彰化縣", "南投縣", "雲林縣", "嘉義縣", "屏東縣",
          "宜蘭縣", "花蓮縣", "臺東縣", "澎湖縣", "金門縣", "連江縣"]
LEGACY = {"臺北縣": "新北市", "桃園縣": "桃園市", "臺中縣": "臺中市", "臺南縣": "臺南市", "高雄縣": "高雄市"}

_session = requests.Session()
_session.headers["User-Agent"] = "ur-directory/1.0 (+https://github.com/Chienfu168/ur-directory)"
REFRESH = False
SLEEP = float(os.environ.get("URDIR_SLEEP", "0.15"))


def log(*a, **k):
    print(*a, **k, file=sys.stderr, flush=True)


def pause(mult: float = 1.0):
    if SLEEP:
        time.sleep(SLEEP * mult)


def http_get(url, params=None, tries=5, timeout=90):
    for i in range(tries):
        try:
            r = _session.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            wait = 2 ** i
            log(f"    ! {type(e).__name__}: {str(e)[:100]} — {wait}s 後重試")
            time.sleep(wait)


# ---------------------------------------------------------------- 快取
def cache_path(name: str) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    return CACHE / name


def cached(name: str, max_age_days: float | None = None) -> Path | None:
    f = cache_path(name)
    if REFRESH or not f.exists():
        return None
    if max_age_days is not None and datetime.fromtimestamp(f.stat().st_mtime) < datetime.now() - timedelta(days=max_age_days):
        return None
    return f


def safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]', "_", s)[:120]


# ---------------------------------------------------------------- 雜湊與 ID
def h12(*parts: str) -> str:
    return hashlib.sha1("|".join(p or "" for p in parts).encode("utf-8")).hexdigest()[:12]


def content_hash(obj) -> str:
    return hashlib.sha1(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- 文字與地址
def norm_tw(s) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("台", "臺")).strip()


def clean(s):
    """去除多餘空白；不改字（公司、公會名稱的「台／臺」必須保留原樣）"""
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s or None


def _district(rest: str) -> str:
    m = re.match(r"(.{1,3}?區)", rest) or re.match(r"(.{1,3}?[鄉鎮市])", rest)
    return m.group(1) if m else ""


def city_district(addr, fallback_city: str = "") -> tuple[str, str]:
    """地址 → (縣市, 鄉鎮市區)。舊縣名轉為升格後名稱；地址沒寫縣市時用 fallback_city"""
    a = norm_tw(addr).replace(" ", "").replace("　", "")
    a = re.sub(r"^\d{3,6}", "", a)
    for old, new in LEGACY.items():
        if a.startswith(old):
            d = _district(a[len(old):])
            return new, (re.sub(r"[鄉鎮市]$", "區", d) if d else "")
    for c in CITIES:
        if a.startswith(c):
            return c, _district(a[len(c):])
    if fallback_city:
        return fallback_city, _district(a)
    m = re.match(r"(.{2}[縣市])", a)
    return (m.group(1) if m else ""), ""


def city_in_text(text) -> str:
    t = norm_tw(text)
    for c in CITIES:
        if c in t:
            return c
    return ""


def iso_date(d) -> str | None:
    """民國或西元日期 → YYYY-MM-DD；認不出就傳回 None"""
    d = str(d or "").strip()
    if not d:
        return None
    if re.fullmatch(r"\d{7}", d):
        y, m, dd = int(d[:3]) + 1911, int(d[3:5]), int(d[5:7])
    elif re.fullmatch(r"\d{8}", d):
        y, m, dd = int(d[:4]), int(d[4:6]), int(d[6:8])
    elif re.fullmatch(r"\d{6}", d):
        y, m, dd = int(d[:2]) + 1911, int(d[2:4]), int(d[4:6])
    else:
        mt = re.fullmatch(r"(\d{2,4})[/.\-年](\d{1,2})[/.\-月](\d{1,2})日?", d)
        if not mt:
            return None
        y, m, dd = int(mt.group(1)), int(mt.group(2)), int(mt.group(3))
        if y < 1000:
            y += 1911
    try:
        return date(y, m, dd).isoformat()
    except ValueError:
        return None


def to_int(v):
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return None


def to_float(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def license_key(s) -> str | None:
    """證號正規化，讓全國檔與縣市檔的同一張證能對上：
    「100年北市地士字第002769號」與「(100)北市地士字第2769號」→ 北市地士|2769"""
    s = norm_tw(s).replace(" ", "")
    nums = re.findall(r"\d+", s)
    if not nums:
        return None
    letters = re.sub(r"[^一-鿿A-Za-z]|[第字號年]", "", s)
    return f"{letters[:6]}|{nums[-1].lstrip('0') or '0'}"


# ---------------------------------------------------------------- JSONL
def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows, key="id"):
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: r.get(key) or "")
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def write_json(path: Path, obj, compact=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), "utf-8")
    else:
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False) + "\n", "utf-8")
