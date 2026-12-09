"""欄位正規化：縣市、日期、名稱、ID。"""
from __future__ import annotations

import hashlib
import re
from datetime import date

CITIES = [
    "臺北市", "新北市", "桃園市", "臺中市", "臺南市", "高雄市",
    "基隆市", "新竹市", "嘉義市",
    "新竹縣", "苗栗縣", "彰化縣", "南投縣", "雲林縣", "嘉義縣", "屏東縣",
    "宜蘭縣", "花蓮縣", "臺東縣", "澎湖縣", "金門縣", "連江縣",
]

# 舊縣市名（升格前）對應到現行名稱
_OLD_CITY = {
    "臺北縣": "新北市", "桃園縣": "桃園市", "臺中縣": "臺中市",
    "臺南縣": "臺南市", "高雄縣": "高雄市",
}

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_DISTRICT_RE = re.compile(r"^(.{1,4}?(?:區|鄉|鎮|市))")


def tw(text: str | None) -> str:
    """統一「台」→「臺」並去掉前後空白與全形空白。"""
    if text is None:
        return ""
    s = str(text).replace("　", " ").strip()
    return s.replace("台", "臺")


def clean(text) -> str | None:
    """去空白；空字串回 None。"""
    if text is None:
        return None
    s = _CTRL.sub("", str(text))
    s = re.sub(r"\s+", " ", s.replace("　", " ")).strip()
    return s or None


def split_city(address: str | None, default_city: str | None = None) -> tuple[str | None, str | None, str | None]:
    """從地址拆出 (縣市, 鄉鎮市區, 完整地址)。地址沒有縣市時補 default_city。"""
    addr = tw(address)
    addr = re.sub(r"^\d{3,6}", "", addr).strip()  # 去掉郵遞區號
    if not addr:
        return (default_city, None, None)
    city = None
    for old, new in _OLD_CITY.items():
        if addr.startswith(old):
            city = new
            break
    if city is None:
        for c in CITIES:
            if addr.startswith(c):
                city = c
                break
    rest = addr
    if city is None:
        if default_city:
            city = default_city
            addr = default_city + addr
        rest = addr[len(city):] if city else addr
    else:
        rest = addr[3:]
    m = _DISTRICT_RE.match(rest)
    district = m.group(1) if m else None
    return (city, district, addr)


def norm_city(text: str | None) -> str | None:
    s = tw(text)
    if not s:
        return None
    s = _OLD_CITY.get(s, s)
    return s if s in CITIES else None


def roc_to_iso(text) -> str | None:
    """民國或西元日期轉 YYYY-MM-DD。接受 1131216、113/12/16、113年12月16日、2025/8/8。"""
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    nums = re.findall(r"\d+", s)
    try:
        if len(nums) == 1:
            n = nums[0]
            if len(n) == 8 and n.startswith(("19", "20")):
                y, m, d = int(n[:4]), int(n[4:6]), int(n[6:])
            elif len(n) in (6, 7):
                y, m, d = int(n[:-4]), int(n[-4:-2]), int(n[-2:])
            else:
                return None
        elif len(nums) >= 3:
            y, m, d = int(nums[0]), int(nums[1]), int(nums[2])
        else:
            return None
        if y < 1000:
            y += 1911
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def iso_to_roc7(d: date) -> str:
    """date → 民國 7 碼（1151204）。"""
    return f"{d.year - 1911:03d}{d.month:02d}{d.day:02d}"


def to_number(text) -> float | None:
    if text is None:
        return None
    s = str(text).replace(",", "").strip()
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return int(v) if v.is_integer() else v


def name_key(name: str | None) -> str:
    """比對用名稱：臺/台統一、去空白與全半形括號差異。"""
    s = tw(name)
    s = s.replace("（", "(").replace("）", ")")
    return re.sub(r"\s+", "", s)


def short_hash(*parts: str | None, length: int = 10) -> str:
    raw = "|".join(name_key(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:length]


def company_id(tax_id: str) -> str:
    return f"co-{tax_id}"


def office_id(office_name: str, city: str | None) -> str:
    return f"of-{short_hash(office_name, city)}"


def org_id(name: str) -> str:
    return f"org-{short_hash(name)}"


def case_id(name: str, approved_date: str | None) -> str:
    return f"case-{short_hash(name, approved_date, length=12)}"
