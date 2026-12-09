# 都更產業名錄（ur-directory）

以政府開放資料整理的**全國都市更新相關業者名錄**，發布成固定格式的靜態 JSON API，供 App、WordPress 外掛與其他程式共用。

- **誰有在做**：從內政部「民間都更事業」核定案件反查實施者，附核定案件數、案件縣市分布、最近核定日。
- **誰有資格做**：經濟部商工登記中，登記都市更新重建業（H701080）、整建維護業（H701090）或名稱相關的公司。
- **周邊專業**：地政士、不動產估價師、建築師、不動產經紀業（官方名冊），以及主要行業為建築工程業的公司（商工登記）。

## 架構

```
政府開放資料 ──► GitHub Actions（每週異動／每月完整）──► 資料 PR（人工審核）
                                                            │ 合併
                                                            ▼
                                     GitHub Pages 靜態 API（/v1/…）＋ Excel／CSV
                                         ▲            ▲             ▲
                                   WordPress 外掛     App      其他程式
```

使用端只讀發布出來的資料，不依賴這裡的程式碼。

## API（v1）

發布後的網址：`https://chienfu168.github.io/ur-directory/`

| 端點 | 內容 |
| --- | --- |
| `v1/index.json` | 總覽：筆數、角色、縣市、所有檔案網址。**使用端從這裡開始** |
| `v1/entities.json` | 全部對象 |
| `v1/by-city/<縣市>.json` | 依縣市分檔 |
| `v1/by-role/<角色>.json` | 依角色分檔 |
| `v1/cases.json` | 核定案件（以 `implementer_ids` 連到對象） |
| `v1/changes/index.json`、`v1/changes/<日期>.json` | 每次更新的新增／修改／移除，供增量同步 |
| `v1/schemas/*.json` | JSON Schema |
| `downloads/ur-directory.xlsx`、`.csv` | 給人看的下載檔 |
| `v1/sync/index.json`、`v1/sync/<角色>/<縣市>.json` | 外部系統線上更新用：依產業 × 縣市切片，附指紋與比對鍵，見 [外部系統線上更新手冊](docs/外部系統線上更新手冊.md) |
| `downloads/partners/` | 平台（ur-promoter-app）產業名錄 CSV 匯入檔，見 [使用端整合](docs/使用端整合.md#五之一平台-csv-匯入ur-promoter-app-產業名錄) |

資料格式見 [docs/資料格式.md](docs/資料格式.md)，串接方式見 [docs/使用端整合.md](docs/使用端整合.md)。

## 專案結構

```
config/industries.yaml   產業設定：要收哪些產業、來源、關鍵字、欄位對應（新增產業只改這裡）
urdir/                   抓取、合併、發布程式（python -m urdir …）
schemas/                 JSON Schema（v1 資料契約）
data/sources/            各產業的來源快照（抓取結果）
data/entities.jsonl      合併後的對象（審核後的正式資料）
data/cases.jsonl         核定案件
data/changes/            每次更新的異動清單
tests/                   單元測試（模擬資料，不連網）
.github/workflows/       測試、連線檢查、更新資料、發布
```

## 本機執行

```bash
pip install -r requirements.txt
python -m urdir check            # 測試能否連到各資料來源
python -m urdir collect          # 全部產業完整抓取（--only land_agent,appraiser 只抓部分；--broad 加掃約 4 萬家建設公司）
python -m urdir weekly           # 只更新上週有異動的公司
python -m urdir merge            # 合併成 data/entities.jsonl，並產出異動清單
python -m urdir validate         # JSON Schema 檢查
python -m urdir build-site       # 產出 site/
```

## 文件

- [資料格式](docs/資料格式.md)：對象、角色、案件、ID 規則、版本政策
- [使用端整合](docs/使用端整合.md)：WordPress 外掛、App 如何讀取與增量同步
- [GitHub Actions 運用說明](docs/GitHub-Actions運用說明.md)：第一次設定、各 workflow、出問題怎麼查
- [外部系統線上更新手冊](docs/外部系統線上更新手冊.md)：依產業、縣市同步，比對既有資料不重複
- [新增產業](docs/新增產業.md)：改 `config/industries.yaml` 擴充地政士以外的類別

## 授權與資料來源

資料來自經濟部商業發展署商工登記公示資料、內政部國土管理署、政府資料開放平臺及各縣市政府，依「政府資料開放授權條款-第1版」使用。轉載請註明來源與擷取日期。名錄中的個人姓名均來自官方公開名冊；如需更正或下架，請開 Issue。
