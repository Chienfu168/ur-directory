"""永久 ID 規則（一經發布不再改變；修改這裡的邏輯等於換掉所有 ID，必須升 API 版本）"""
from .common import h12, license_key, norm_tw


def company_id(ban: str) -> str:
    return f"co-{ban}"


def professional_id(role: str, license_no: str | None, person: str | None, office: str | None) -> str:
    lk = license_key(license_no) if license_no else None
    if lk:
        return "pro-" + h12(role, lk)
    return "pro-" + h12(role, "", norm_tw(person), norm_tw(office))


def org_id(kind: str, name: str, city: str | None) -> str:
    return "org-" + h12(kind, norm_tw(name), norm_tw(city))


def case_id(name: str, city: str | None) -> str:
    return "case-" + h12(norm_tw(name), norm_tw(city))
