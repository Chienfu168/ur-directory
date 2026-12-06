from datetime import date

from urdir.normalize import (case_id, clean, company_id, name_key, office_id, roc_to_iso, iso_to_roc7,
                             split_city, to_number)


def test_roc_dates():
    assert roc_to_iso("1131216") == "2024-12-16"
    assert roc_to_iso("0641012") == "1975-10-12"
    assert roc_to_iso("113/12/16") == "2024-12-16"
    assert roc_to_iso("107年08月23日") == "2018-08-23"
    assert roc_to_iso("2025/8/8") == "2025-08-08"
    assert roc_to_iso("1190531") == "2030-05-31"
    assert roc_to_iso("") is None
    assert roc_to_iso("1131340") is None


def test_roc7():
    assert iso_to_roc7(date(2026, 12, 4)) == "1151204"


def test_split_city():
    assert split_city("台北市萬華區西藏路191號") == ("臺北市", "萬華區", "臺北市萬華區西藏路191號")
    assert split_city("南區南和路199號", "臺中市") == ("臺中市", "南區", "臺中市南區南和路199號")
    assert split_city("彰化縣彰化市民族路399號")[:2] == ("彰化縣", "彰化市")
    assert split_city("臺北縣板橋區文化路1號")[0] == "新北市"
    assert split_city("100臺北市中正區重慶南路1段1號")[0] == "臺北市"
    assert split_city(None, "南投縣") == ("南投縣", None, None)


def test_numbers_and_ids():
    assert to_number("3,792.68") == 3792.68
    assert to_number("500") == 500
    assert to_number("") is None
    assert company_id("00113850") == "co-00113850"
    assert name_key("台灣 （股）") == name_key("臺灣(股)")
    assert office_id("力文聯合事務所", "臺北市") == office_id("力文聯合事務所 ", "臺北市")
    assert case_id("案", "2025-01-01").startswith("case-")


def test_clean_strips_control_chars():
    assert clean("\x97生才實業股份有限公司 ") == "生才實業股份有限公司"
    assert clean("  ") is None
