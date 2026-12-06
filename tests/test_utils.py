from urdir import common as C
from urdir import ids


def test_city_district():
    assert C.city_district("高雄市前鎮區中山二路1號") == ("高雄市", "前鎮區")
    assert C.city_district("台北縣三重市重新路3段202號2樓") == ("新北市", "三重區")
    assert C.city_district("桃園縣桃園市金門二街26號") == ("桃園市", "桃園區")
    assert C.city_district("彰化縣彰化市民族路399號") == ("彰化縣", "彰化市")
    assert C.city_district("宜蘭縣羅東鎮南門路65號") == ("宜蘭縣", "羅東鎮")
    assert C.city_district("臺中市中區臺灣大道一段259號") == ("臺中市", "中區")
    assert C.city_district("100臺北市中正區汀州路") == ("臺北市", "中正區")
    assert C.city_district("大同區延平北路四段1號", "臺北市") == ("臺北市", "大同區")


def test_iso_date():
    assert C.iso_date("1131118") == "2024-11-18"
    assert C.iso_date("116/02/23") == "2027-02-23"
    assert C.iso_date("2025/8/8") == "2025-08-08"
    assert C.iso_date("20250808") == "2025-08-08"
    assert C.iso_date("1130231") is None
    assert C.iso_date("") is None


def test_license_key_matches_across_sources():
    a = C.license_key("100年北市地士字第002769號")
    b = C.license_key("(100)北市地士字第2769號")
    assert a == b
    assert C.license_key("105年高市地士字第000123號") != a


def test_ids_are_stable():
    # ID 規則一經發布不可改變；這些值改了代表所有使用端的連結會壞
    assert ids.company_id("12345678") == "co-12345678"
    assert ids.professional_id("land_agent", "100年北市地士字第002769號", "林伯樹", "x") == \
        ids.professional_id("land_agent", "(100)北市地士字第2769號", "別名", "y")
    assert ids.professional_id("land_agent", "100年北市地士字第002769號", None, None) == "pro-" + C.h12("land_agent", "北市地士|2769")
    assert ids.org_id("association", "某某都市更新會", "臺北市").startswith("org-")
    assert ids.case_id("A案", "新北市") == ids.case_id(" A案 ", "新北市")
