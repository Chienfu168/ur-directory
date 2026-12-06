# GitHub Actions 運用說明

## 總覽

| workflow | 做什麼 | 什麼時候跑 | 需要的設定 |
| --- | --- | --- | --- |
| 測試（`ci.yml`） | 單元測試（模擬資料，不連網）＋ data/ 的 JSON Schema 檢查 | push 到 main、每個 PR | 無 |
| 資料來源連線檢查（`connectivity.yml`） | 逐一連線測試商工登記、資料開放平臺、各縣市資料主機 | 手動 | 無 |
| 更新名錄資料（`update-data.yml`） | 抓取 → 合併 → 檢查 → **開 PR** | 每週一（異動增量）、每月 3 日（完整重抓）、手動 | 允許 Actions 開 PR |
| 發布到 GitHub Pages（`publish.yml`） | 產出靜態 API 與 Excel／CSV 並發布 | main 上的 data/ 有變動（合併資料 PR 後）、手動 | Pages 來源設為 GitHub Actions |

資料流向：

```
商工登記／內政部／資料開放平臺／各縣市
        │  update-data.yml（每週、每月）
        ▼
   資料 PR（data/update 分支）──人工檢查──► 合併到 main
                                              │ publish.yml
                                              ▼
                              https://chienfu168.github.io/ur-directory/
                                   ▲         ▲         ▲
                              WordPress     App     其他程式
```

## 第一次設定

1. **允許 Actions 寫入與開 PR**：Settings → Actions → General → Workflow permissions，選「Read and write permissions」，並勾選「Allow GitHub Actions to create and approve pull requests」。
2. **啟用 Pages**：Settings → Pages → Build and deployment → Source 選「GitHub Actions」。
   免費方案的 GitHub Pages 需要 repo 是公開的；私有 repo 需要付費方案。
3. **連線檢查**：Actions → 資料來源連線檢查 → Run workflow。全部 OK 再往下；有 FAIL 的看下方「出問題怎麼查」。
4. **第一次完整抓取**：Actions → 更新名錄資料 → Run workflow，mode 選 `full`。約 20～40 分鐘，完成後會開一個「資料更新」PR。
5. **檢查並合併 PR**：看 PR 說明裡的筆數表與「需要注意的資料集」。合併後 `publish.yml` 會自動發布。
6. （選用）**掃描建設公司**：mode 選 `broad`，會掃描名稱含建設、開發、不動產等約 4 萬家公司，找出有登記都更營業項目的。需數小時；若超過時限中斷，再跑一次會從快取接續。做過一次後，每週增量更新會自動補上新登記的公司。

不需要設定任何 Secret：資料全是公開資料，發布用的是 GitHub 內建權限。

## 更新名錄資料（update-data.yml）

### 三種模式

| mode | 內容 | 時間 |
| --- | --- | --- |
| `weekly` | 查上週有核准變更的公司（全國每天約數百家），重新判斷營業項目，新增、更新或移除；實施者的地址、代表人、狀態也一併更新 | 約 10～20 分鐘 |
| `full` | 所有啟用的產業整份重抓（核定案件、名稱關鍵字公司、各縣市名冊） | 約 20～40 分鐘 |
| `broad` | `full` ＋ 掃描約 4 萬家建設／開發公司 | 數小時 |

手動執行的其他選項：

- `only`：只重抓某些產業，例如 `land_agent,appraiser`
- `days`：weekly 往回查幾天（例如中間停了一陣子，可設 30）
- `dry_run`：試算，結果以 artifact 提供下載，不開 PR
- `allow_mass_removal`：見下方「移除保護」

### 步驟

1. 先跑單元測試，失敗就停止，不抓資料。
2. 還原快取（`.cache/`：營業項目、資料集等），中斷後重跑可接續。
3. 抓取，寫入 `data/sources/<產業>.jsonl`。
4. 儲存快取（失敗也會存）。
5. 合併成 `data/entities.jsonl`、`data/cases.jsonl`，與上一版比較產出 `data/changes/<日期>.json`。
6. JSON Schema 檢查，不通過就不開 PR。
7. 開 PR（或試算模式上傳 artifact），執行摘要也會顯示在該次執行頁面。

### 為什麼這樣設計

- **先開 PR 不直接發布**：名錄含個人姓名與事務所地址，來源偶爾也會出錯，人看過再上線。
- **來源抓到 0 筆就保留舊資料**：某個縣市網站暫時掛掉，不會把該類資料清空。
- **移除保護**：一次移除超過 20% 的對象時，合併會中止且不寫入任何資料，通常代表來源故障。確認真的是來源大量下架，再以 `allow_mass_removal` 重跑。
- **內容沒變就不改 `updated` 日期**：使用端可以只同步真正變動的資料，PR 的差異也只會出現真的有變的列。
- **一行一筆、依 ID 排序的 JSONL**：PR 裡的 diff 就是逐筆的增刪改，好審。
- **增量用「公司資料異動查詢」**：不必每週重掃 4 萬家，也不會碰到單一 job 6 小時的上限。

## 發布（publish.yml）

main 上 `data/`、`schemas/` 或發布程式有變動時執行：先跑 JSON Schema 檢查，再產出 `site/`（`v1/` API、Excel／CSV、說明頁），部署到 GitHub Pages。

網址：`https://chienfu168.github.io/ur-directory/`

## 出問題怎麼查

| 狀況 | 原因與處理 |
| --- | --- |
| 連線檢查某個主機 FAIL | 該網站可能擋海外 IP 或暫時故障。過幾小時再試；若一直失敗，改在臺灣的電腦上執行（本機跑 `python -m urdir collect` 後把 data/ 推上來開 PR），或設定 self-hosted runner |
| PR 的「需要注意的資料集」有「失敗：404」 | 資料集下架或改編號。到 data.gov.tw 搜尋新的名冊，更新 `config/industries.yaml` 的 `dataset_ids` |
| 「對不到欄位」 | 該名冊的欄位名稱沒見過。把欄位名稱加進 `field_map`（見 [新增產業](新增產業.md)） |
| 「沒有 CSV/JSON 可下載」 | 該縣市只提供 XLS／ODS。目前略過，可向該縣市申請提供 CSV |
| 合併步驟失敗：「這次會移除 … 筆」 | 移除保護觸發。看哪一類資料不見了；確認是來源真的下架才用 `allow_mass_removal` |
| 開 PR 步驟失敗：權限錯誤 | 第一次設定的步驟 1 沒做 |
| 發布失敗：Pages 未啟用 | 第一次設定的步驟 2 沒做 |
| 排程沒有跑 | repo 60 天沒有任何 commit 時，GitHub 會自動停用排程。到 Actions 頁面重新啟用；平常每週的資料 PR 合併就會避免這個情況 |
| broad 模式逾時 | 正常。再跑一次，會從快取接續 |
| 網站上看不到新資料 | 確認資料 PR 已合併、publish.yml 執行成功；GitHub Pages 有約 10 分鐘快取 |
