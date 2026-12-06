"""測試用假資料來源：不連網，模擬商工登記 API 與政府資料開放平臺"""
import json
import shutil
from pathlib import Path

import pytest

from urdir import common as C
from urdir.sources import gcis, opendata

REPO = Path(__file__).resolve().parent.parent


class Resp:
    def __init__(self, content=b"", text=None):
        self.content = content if text is None else text.encode("utf-8")
        self.text = text if text is not None else content.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.text)


CATALOG = (
    '"資料集識別碼","資料集名稱","其他"\n'
    '"8201","民間都更事業","x"\n"25111","地政士開業資料","x"\n"134674","臺北市開業地政士名冊","x"\n'
    '"9517","建築師開業登記資訊","x"\n"131809","臺北市開業不動產估價師名冊","x"\n'
    '"87055","107年高雄市不動產估價師清冊","x"\n"99999","臺北市地政士開業人數統計","x"\n'
    '"55555","嘉義縣地政士開業名冊","x"\n'
)


def _meta(title, fmt, enc, url):
    return {"result": {"title": title, "distribution": [
        {"resourceFormat": fmt, "resourceCharacterEncoding": enc, "resourceDownloadUrl": url}]}}


METAS = {
    "8201": _meta("民間都更事業", "CSV", "UTF-8", "https://x/8201"),
    "25111": _meta("地政士開業資料", "CSV", "UTF-8", "https://x/25111"),
    "134674": _meta("臺北市開業地政士名冊", "CSV", "UTF-8", "https://x/134674"),
    "9517": _meta("建築師開業登記資訊", "CSV", "BIG5", "https://x/9517"),
    "131809": _meta("臺北市開業不動產估價師名冊", "CSV", "BIG5", "https://x/131809"),
    "87055": _meta("107年高雄市不動產估價師清冊", "JSON", "UTF-8", "https://x/87055"),
    "55555": {"result": {"title": "嘉義縣地政士開業名冊",
                         "distribution": [{"resourceFormat": "XLS", "resourceDownloadUrl": "https://x/x"}]}},
}

RESOURCES = {
    "https://x/8201": (
        "﻿處理方式,縣市,鄉鎮市區,案名,  更新單元面積(㎡)  ,案件類型,實施者,事業計畫核定日期\r\n"
        '重建,新北市,新莊區,A案,"3,792.68",民間自辦,旺群建設股份有限公司,2025/8/8\r\n'
        "重建,臺北市,中山區,B案,2141,民間自辦,旺群建設股份有限公司,2024/1/5\r\n"
        "重建,臺北市,北投區,C案,1627,民間自辦,臺北市北投區行義段更新單元都市更新會,2025/8/5\r\n"
        "整維,新北市,三峽區,D案,6919,政府主導,臺北縣政府,2003/11/13\r\n"
        "重建,臺北市,大安區,E案,800,民間自辦,好室都市更新服務股份有限公司,2023/3/3\r\n"
        "重建,臺中市,西區,F案,900,民間自辦,查無此公司股份有限公司,2022/2/2\r\n"
    ),
    "https://x/25111": (
        "﻿Name,YYYMMDD_ROC_of_license,Validity_period_of_license,License_No,PractingCause,OfficeType,"
        "OfficeName,OfficeAddress,Fax,Name_of_Registration_with_the_guild\r\n"
        "林伯樹,111/10/24,116/02/23,100年北市地士字第002769號,自行開業,單獨開業,林伯樹地政士事務所,"
        "臺北市大同區延平北路四段1號,02-22642128,社團法人台北市地政士公會\r\n"
        "王小明,111/10/24,116/02/23,105年高市地士字第000123號,自行開業,單獨開業,明明地政士事務所,"
        "高雄市苓雅區四維路1號,07-1,高雄市地政士公會\r\n"
    ),
    "https://x/134674": (
        "姓名,開業證書字號,執照有效期限,事務所名稱,事務所地址,事務所電話\n"
        "林伯樹,(100)北市地士字第2769號,1160223,林伯樹地政士事務所,大同區延平北路四段1號,(02)2555-0000\n"
    ),
    "https://x/9517": (
        "開業證號,事務所名稱,事務所所在地,建築師姓名\n"
        "乙等字第O000072號,瑞銘建築師事務所,彰化縣彰化市民族路399號,賴江湖\n"
        "工師乙字第B000001號,全力建築師事務所,台北縣三重市重新路3段202號2樓,詹阿龍\n"
    ).encode("cp950"),
    "https://x/131809": (
        "臺北市開業不動產估價師名冊 更新頻率：每季\n\n"
        "姓名,開業證書字號,有效期限,事務所名稱,事務所地址,事務所電話\n"
        "遲維新,91北市估字第000001號,1190531,信義不動產估價師聯合事務所,臺北市信義區信義路5段100號,(02)27557666\n"
    ).encode("cp950"),
    "https://x/87055": json.dumps([{"Seq": "1", "估價師姓名": "陳大文", "開業證書有效期限": "1150101",
                                    "事務所名稱": "大文估價師事務所", "事務所地址": "高雄市前鎮區中山二路1號"}],
                                   ensure_ascii=False),
}


def company(ban, name, rep, loc, setup, status="01", desc="核准設立", cap=1000000):
    return {"Business_Accounting_NO": ban, "Company_Name": name, "Company_Status": status,
            "Company_Status_Desc": desc, "Capital_Stock_Amount": cap, "Paid_In_Capital_Amount": cap,
            "Responsible_Name": rep, "Company_Location": loc, "Company_Setup_Date": setup}


class FakeWorld:
    def __init__(self):
        self.companies = {c["Business_Accounting_NO"]: c for c in [
            company("00224080", "好室都市更新服務股份有限公司", "林庭暉", "高雄市三民區博愛一路391號4樓", "1131118"),
            company("12345678", "旺群建設股份有限公司", "王旺", "新北市新莊區中正路1號", "0900101", cap=90000000),
            company("87654321", "某某建築經理股份有限公司", "甲", "台北市信義區1號", "1000101"),
            company("11112222", "新加入建設股份有限公司", "乙", "臺中市西屯區2號", "1100101"),
            company("33334444", "都更退場股份有限公司", "丙", "臺北市大安區3號", "1000101"),
        ]}
        self.items = {"00224080": ["H701080", "I103060"], "12345678": ["H701010", "H701080"],
                      "87654321": ["H701010"], "11112222": ["H701010"], "33334444": ["H701080"]}
        self.changes = {}   # 民國日期 → [統編]
        self.calls = []

    def get(self, url, params=None, tries=5, timeout=90):
        self.calls.append(url)
        if url == opendata.CATALOG:
            return Resp(text=CATALOG)
        if url.startswith("https://data.gov.tw/api/v2/rest/dataset/"):
            did = url.rsplit("/", 1)[1]
            if did not in METAS:
                raise RuntimeError("404 Not Found")
            return Resp(text=json.dumps(METAS[did], ensure_ascii=False))
        if url in RESOURCES:
            v = RESOURCES[url]
            return Resp(content=v) if isinstance(v, bytes) else Resp(text=v)
        if url.startswith(gcis.API):
            flt = params["$filter"]
            api = url[len(gcis.API):]
            out = []
            if api == gcis.ITEMS:
                c = self.companies.get(flt.split()[-1])
                if c:
                    out = [{**{k: c[k] for k in ("Business_Accounting_NO", "Company_Name", "Company_Status",
                                                 "Company_Status_Desc", "Company_Setup_Date")},
                            "Cmp_Business": [{"Business_Item": x} for x in self.items.get(c["Business_Accounting_NO"], [])]}]
            elif api == gcis.BASIC:
                c = self.companies.get(flt.split()[-1])
                out = [c] if c else []
            elif api == gcis.KEYWORD:
                kw = flt.split(" like ")[1].split(" and ")[0]
                st = flt.split()[-1]
                out = [c for c in self.companies.values() if kw in c["Company_Name"] and c["Company_Status"] == st]
            elif api == gcis.CHANGES:
                out = [{"Business_Accounting_NO": b, "Company_Name": self.companies[b]["Company_Name"]}
                       for b in self.changes.get(flt.split()[-1], [])]
            return Resp(text=json.dumps(out, ensure_ascii=False) if out else "")
        raise RuntimeError(f"沒有模擬的網址：{url}")


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    shutil.copytree(REPO / "config", root / "config")
    shutil.copytree(REPO / "schemas", root / "schemas")
    monkeypatch.setattr(C, "ROOT", root)
    monkeypatch.setattr(C, "CONFIG", root / "config" / "industries.yaml")
    monkeypatch.setattr(C, "DATA", root / "data")
    monkeypatch.setattr(C, "SOURCES", root / "data" / "sources")
    monkeypatch.setattr(C, "SITE", root / "site")
    monkeypatch.setattr(C, "SCHEMAS", root / "schemas")
    monkeypatch.setattr(C, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(C, "TODAY", "2026-12-06")
    monkeypatch.setattr(C, "SLEEP", 0)
    monkeypatch.setattr(C, "REFRESH", False)
    w = FakeWorld()
    monkeypatch.setattr(C, "http_get", w.get)
    w.root = root
    return w
