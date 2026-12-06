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
| `update-data.yml` | 更新資料 | 每週一 06:30（異動）、每月 2 日 02:00（完整）、手動 | 抓取 → 合併 → 檢查 → 開 PR（分支 `data/update`） |
| `publish.yml` | 發布 | `main` 有推送、手動 | 產出 `site/` → 部署到 GitHub Pages |

時間都是臺灣時間；cron 寫的是 UTC。

### 更新資料的兩種模式

- **weekly**：用商工登記「公司資料異動查詢」抓過去 7 天有異動的公司，逐家查營業項目，增補或移除都更相關公司。名冊與核定案件不動。約 10–30 分鐘。
- **full**：全部產業重新抓。排程的完整更新會加 `--broad`（加掃名稱含建設、開發、營造、不動產的約 4 萬家公司），要跑數小時；加掃進度用 Actions cache 保存，逾時中斷下次會接著跑。

手動執行時可以只抓部分產業，例如 `only` 填 `land_agent,appraiser`。

## 三、審核資料 PR

PR 內文會列出：

- 對象總數與新增／修改／移除筆數
- 各角色筆數、各來源抓到的筆數
- 新增、移除、修改的前 30 筆（完整清單在 `data/changes/<日期>.json`）

**要特別看的**：

- **移除筆數突然很大**：通常是來源改了欄位名稱或檔案壞掉，不是真的大量歇業。此時不要合併，看 Actions 記錄。
- **某來源筆數變 0 或驟減**：同上。
- 修改欄位集中在 `people`、`address` 屬正常異動。

確認沒問題就合併；不想要這次更新就關閉 PR（下次排程會重新產生）。

## 四、出問題怎麼查

| 狀況 | 看哪裡 | 常見原因與處理 |
| --- | --- | --- |
| 連線檢查紅燈 | Actions → 連線檢查 → 記錄中 `NG` 的那行 | 來源網站維護或改網址。改網址就更新 `config/industries.yaml` 的 `url` |
| 回應「非授權介接之IP」 | 更新資料記錄 | 用到了需要授權 IP 的 GCIS API。本專案只用免授權端點，若官方改政策需改用自架 runner |
| 回應「系統忙碌」 | 更新資料記錄 | GCIS 尖峰時段限流，程式會自動重試；持續失敗就調高 `gcis.throttle_seconds` |
| 「欄位對不上：缺 …」 | 更新資料記錄 | 來源改了欄位名稱，照錯誤訊息裡的「實際欄位」修改 `columns` |
| 某產業「抓取失敗」但其他成功 | 更新資料記錄 | 單一產業失敗不影響其他產業，該產業沿用上次快照；PR 照常開出 |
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
