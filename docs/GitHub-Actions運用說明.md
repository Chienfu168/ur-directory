# GitHub Actions 運用說明

## 一、第一次設定（只做一次）

到 repo 的 **Settings**：

1. **Pages** → Build and deployment → Source 選 **GitHub Actions**。
2. **Actions → General** → Workflow permissions：
   - 選 **Read and write permissions**
   - 勾 **Allow GitHub Actions to create and approve pull requests**（「更新資料」要開 PR）
3. （建議）**Branches** → 對 `main` 加保護規則，要求 PR 才能合併、要求「測試」通過。

設定完到 **Actions** 頁手動跑一次「更新資料」（mode 選 `full`），審核 PR 合併後「發布」就會把網站推上去。

## 二、各 workflow

| 檔案 | 名稱 | 何時跑 | 做什麼 |
| --- | --- | --- | --- |
| `test.yml` | 測試 | 推送程式、開 PR | 單元測試（模擬資料，不連網）＋檢查現有資料符合 Schema |
| `check-sources.yml` | 連線檢查 | 每週一 06:00、手動 | 測試每個資料來源能否連上 |
| `update-data.yml` | 更新資料 | 每週一 06:30（異動＋`schedule: weekly` 的產業）、每月 2 日 02:00（依各產業 `schedule`）、手動 | 抓取 → 合併 → 檢查 → 開 PR（分支 `data/update`） |
| `publish.yml` | 發布 | `main` 有推送、手動 | 產出 `site/` → 部署到 GitHub Pages |

時間都是臺灣時間；cron 寫的是 UTC。

### 更新資料的兩種模式

- **weekly**：用商工登記「公司資料異動查詢」抓過去 7 天有異動的公司，逐家查營業項目，增補或移除都更相關公司。接著完整抓 `schedule: weekly` 的產業（目前沒有）。其他名冊與核定案件不動。約 10–30 分鐘。
- **full**：重新抓產業。
  - 排程（每月 2 日）只抓這個月該抓的：`schedule` 是 `weekly`、`monthly`（預設）的產業，1、4、7、10 月再加 `quarterly`；`manual` 的不抓。用 `python -m urdir due monthly` 算出清單。
  - 排程的完整更新會加 `--broad`（加掃名稱含建設、開發、營造、不動產的約 4 萬家公司），要跑數小時；加掃進度用 Actions cache 保存，逾時中斷下次會接著跑。
  - 手動執行時不看 `schedule`：`only` 留空＝全部啟用的產業。

各產業的 `schedule` 設定見 [新增產業](新增產業.md)「更新頻率」。目前全部產業都是預設的 `monthly`，跟改版前的行為一樣。

手動執行時可以只抓部分產業，例如 `only` 填 `land_agent,appraiser`。

### 移除保護

來源筆數變 0、比上次少超過 20%，或下載失敗時，程式**不會覆蓋上次的資料**：

- 名冊的單一來源（例如某縣市估價師名冊）：只有那個來源沿用上次的紀錄，其他照常更新。
- 整個產業（核定案件、都更公司）：保留上次快照。
- PR 內文最上方會出現「⚠ 抓取警告」，來源筆數表會標「沿用 ○○」。

門檻在 `config/industries.yaml` 的 `guard`，產業或來源可以各自調整。確認是真的大量減少（例如官方清理過期名冊）時，手動執行「更新資料」並勾選 `force`，或在本機跑 `python -m urdir collect --only <產業> --force`。

這個保護是為了串接的外部系統：它們會依同步檔做下架，來源壞一次就可能讓所有系統一次下架上千筆。

## 三、審核資料 PR

PR 內文會列出：

- 對象總數與新增／修改／移除筆數
- 各角色筆數、各來源抓到的筆數
- 新增、移除、修改的前 30 筆（完整清單在 `data/changes/<日期>.json`）

**要特別看的**：

- **移除筆數突然很大**：通常是來源改了欄位名稱或檔案壞掉，不是真的大量歇業。此時不要合併，看 Actions 記錄。
- **某來源筆數變 0 或驟減**：通常已被移除保護擋下（PR 最上方有警告）。去看那個來源網站是否異常；沒擋下的就不要合併。
- **有「⚠ 抓取警告」**：被擋下的來源沿用了上次資料，這次 PR 可以照常合併；但要追查來源，必要時改設定或用 `force` 重跑。
- 修改欄位集中在 `people`、`address` 屬正常異動。

確認沒問題就合併；不想要這次更新就關閉 PR（下次排程會重新產生）。

## 四、出問題怎麼查

| 狀況 | 看哪裡 | 常見原因與處理 |
| --- | --- | --- |
| 連線檢查紅燈 | Actions → 連線檢查 → 記錄中 `NG` 的那行 | 來源網站維護或改網址。改網址就更新 `config/industries.yaml` 的 `url` |
| 回應「非授權介接之IP」 | 更新資料記錄 | 用到了需要授權 IP 的 GCIS API。本專案只用免授權端點，若官方改政策需改用自架 runner |
| 回應「系統忙碌」 | 更新資料記錄 | GCIS 尖峰時段限流，程式會自動重試；持續失敗就調高 `gcis.throttle_seconds` |
| 「欄位對不上：缺 …」 | 更新資料記錄 | 來源改了欄位名稱，照錯誤訊息裡的「實際欄位」修改 `columns` |
| 某產業「抓取失敗」或「保護：…」但其他成功 | PR 內文的抓取警告、更新資料記錄 | 單一產業或來源失敗不影響其他，失敗的沿用上次資料；PR 照常開出。全部產業都失敗時 workflow 才會失敗 |
| validate 失敗 | 更新資料或發布記錄 | 程式產出不符 Schema，先在本機 `python -m urdir validate` 重現 |
| 網站沒更新 | Actions → 發布 | 確認 PR 已合併且發布成功；Pages 有快取約 10 分鐘 |
| GitHub 境外 IP 被擋 | 連線檢查 | 部分政府網站會擋海外連線。改用自架 runner（`runs-on: self-hosted`），在臺灣的機器上跑 |

## 五、本機手動更新（備援）

```bash
python -m urdir collect
python -m urdir merge
python -m urdir validate
git switch -c data/manual-$(date +%F)
git add data && git commit -m "資料更新（手動）"
git push -u origin HEAD   # 再到 GitHub 開 PR
```
