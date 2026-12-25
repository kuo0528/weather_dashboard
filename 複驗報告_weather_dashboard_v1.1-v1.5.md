# weather_dashboard v1.1–v1.5 修復複驗＋回歸報告

> 驗收者：測試工程師（獨立實測，不採信自檢）
> 日期：2026-12-25（Asia/Shanghai）
> 受測版本：`/home/trae/weather_dashboard/app`（已同步到 `/workspace/weather_dashboard-cyga5g77/app`，**我未修改任何產品程式碼**）
> 前次報告：[驗收報告_weather_dashboard_v1.1-v1.5.md](computer:///workspace/weather_dashboard-cyga5g77/驗收報告_weather_dashboard_v1.1-v1.5.md)
> 本次腳本與原始結果：[qa_verification](computer:///workspace/weather_dashboard-cyga5g77/qa_verification)
> 新截圖：[evidence](computer:///workspace/weather_dashboard-cyga5g77/evidence)

---

## 0. 結論

| 分類 | 結果 |
| --- | --- |
| 3 個必修缺陷 | **3 項全部修好**（其中「送出後停在結果區」在主測寬度 360–414px 成立，但 320px 會遮住徽章，見 R1） |
| 5 個建議項 | **5 項全部改善**（手機圖例字級 11.43px 仍低於 12.7，見 R2） |
| 回歸 | **全部通過**：HTTP 30/30、降級 7/7、清理 2/2、資料層 30/30、洞察 15/15、字型 4/4、補充 8/8、前端 14/14、冷卻 6/6、標註幾何 20/20 |
| 開發測試（自行重跑） | `pytest tests` **67 passed**；`test_app.py` **5 passed** |
| 新問題 | 沒有功能性新問題；1 個寬度相依瑕疵（R1）、1 個字級未達標（R2）、1 個語意待確認（R3） |
| 服務 | <http://127.0.0.1:5000/>（執行中，port 5000） |

**一句話**：開發確實在程式層修掉了我上次報的三個必修與五個建議；我以獨立實測驗證都成立，只剩「sticky 高度寫死 268px」在 320px 這種更窄螢幕會遮住狀態徽章，以及手機圖例 9pt（11.43 CSS px）仍偏小。

---

## 1. 必修缺陷複驗

### D1 超長非法 city 撐破 375px 版面 → **已修復**

- **實測**：`/?city=` + 200 個 `A`，375×667：`scrollWidth = 375`、`clientWidth = 375`、溢出元素 0。
- **提示**：畫面顯示「縣市參數無效（AAAAAAAAAAAA…），已顯示 台北市。」（截斷 12 字＋`…`，提示總長 30 字）。
- **程式對照**：`_preview()` 截斷 + `.notices` 加 `overflow-wrap:anywhere`；我另測 3 個非法城市同時出現也不溢出。
- **證據**：[修復後截圖](computer:///workspace/weather_dashboard-cyga5g77/evidence/ui_375_long_invalid_city.png)

### D2 表單送出後回到頁首 → **已修復（有 1 個寬度殘留，R1）**

- **實測（375×667）**：捲到 `scrollY=695` → 點「更新顯示」→ 新頁 `scrollY=100`、`location.hash="#result"`；狀態列 `top=267.7`、sticky 控制列 `bottom=270.4`、狀態徽章 `top=281.7` → **徽章與文字完整可見**。
- **證據**：[送出後畫面](computer:///workspace/weather_dashboard-cyga5g77/evidence/ui_375_after_submit.png)（可見停在狀態列，未被控制列蓋住內容）
- **殘留**：狀態卡頂緣仍有 **2.7px** 被 sticky 控制列壓住（卡片圓角邊框，非文字）；320×568 時控制列高 291.5px，`scroll-margin-top:268px` 不足 → **徽章被遮 9px**（詳見 R1）。

### D3 days 對 `1_0`／全形／阿拉伯數字 → **已修復**

| 輸入 | 結果 | 提示 |
| --- | --- | --- |
| `1_0` | 5 天 | 「天數「1_0」必須是 1–7 的整數，已改用預設 5 天。」 |
| `１`（全形） | 5 天 | 「天數「１」必須是 1–7 的整數…」 |
| `٣`（阿拉伯） | 5 天 | 「天數「٣」必須是 1–7 的整數…」 |
| `+3` | 5 天 | 「天數「+3」必須是 1–7 的整數…」 |
| `abc`、`3.5` | 5 天 | 同上（非純數字） |
| `0` / `-3` / `8` / `99` / 20 位大數 | 1 / 5 / 7 / 7 / 7 | 0、8、99、大數走「僅支援 1–7 天，已調整」；`-3` 因含符號視為非法回退 5 |

- **ASCII 越界仍夾回 1/7**：`days=0→1`、`days=8→7`、`days=99→7`，全部 200 且有提示。
- **程式對照**：`re.fullmatch(r"[0-9]+", raw_value)` 後才轉 `int`。

---

## 2. 建議項複驗

| 項目 | 結果 | 證據 |
| --- | --- | --- |
| 單市與手機三市標註在繪圖區內、不與線重疊 | **通過** | 5 種組合（單市 desktop/mobile、3 市 desktop/max、3 市 mobile/both、2 市 mobile/max）共 20 項幾何檢查：越界 0、標註互相重疊 0；折線若穿過標註框，該標註都有 alpha 0.72 白底遮蓋（實測交叉僅 1/12/3 個取樣點，全部被遮蓋），目視無文字被線切過 |
| 單市失敗時 alt 不含失敗城市 | **通過** | alt 變成「台北市 3 日氣溫預報圖，資料時間 …」，不再出現高雄市；圖片標題也只剩台北市 |
| 手機圖字級達 12.7 CSS px 且可讀 | **通過（資料標註 12.70px，圖例 11.43px 待改善）** | 375px 實測圖片顯示寬 343px、natural 600×536；換算 title 17.78、axis 15.24、tick 13.97、**annotation 12.70**、legend 11.43 CSS px |
| README 字型說明與實作一致 | **通過** | README 明寫「`.ttc` 只註冊第一個 face（本環境實測為 Noto Sans CJK JP），程式會直接採用；另裝單一語系字型會優先選到」；實測 `ACTIVE_FONT=Noto Sans CJK JP`，與文件一致 |
| 斷網冷卻只打一次上游 | **通過（冷卻期內 0 次；首次失敗仍是 3 次重試）** | 代理計數：首次請求 CONNECT×3（1.53s，2 次退避）→ 冷卻期內同 key 請求 CONNECT×0（0.01s，文案「7 秒後才會再嘗試」）→ 手動 `refresh=1` 也 0 次 → 其他城市 key 不受影響（+1 並成功）→ 冷卻結束後 +1 恢復 |

**標註修正細節**：`13.1°C`、`21.0°C` 等原本壓在線上的標註，現在都由「上下翻轉＋白底＋clip」處理，全部落在座標區內；`28.1°C` 不再跑到標題帶。

---

## 3. 回歸（前次通過項重驗）

| 項目 | 結果 | 證據摘要 |
| --- | --- | --- |
| 字型與 `°C` 渲染 | 通過 | `Noto Sans CJK JP`，標題/軸/圖例/12 縣市名＋`°C` 缺字 0、警告 0；[桌機圖](computer:///workspace/weather_dashboard-cyga5g77/evidence/chart_single_desktop.png) |
| 參數白名單（非法/越界/未知城市/4 市/重複） | 通過 | 30 項 HTTP 檢查全過，含新 `days` 規則 |
| 快取 TTL／立即更新／三態／重啟清空 | 通過 | 重複載入 0.01s 且 API 不增；`refresh=1` +1；stale 顯示舊圖＋時間；重啟 static 0 張再重建 |
| 併發 single-flight 與檔名錯配 | 通過 | 8 個冷啟（Taoyuan/6）只打 1 次；20 個交錯請求兩個圖片路徑各一，PNG 與獨立重繪 md5 相同 |
| 多市疊圖與南北溫差 | 通過 | 2/3 市出圖；結論「7.5°C（12/25 高雄 28.1 / 台北 20.6）」與手算一致；4 市截斷；`[A,B]`＝`[B,A]` 同快取 |
| 一週洞察 | 通過 | 15 項人造測資（null／單日／全 null／持平／上限）；`days=1` 只回單日；多市不出現單市洞察 |
| 375/390 佈局 | 通過 | 375：`scrollWidth=375`；390 三市 7 天雙線：`scrollWidth=390`、溢出 0；觸控最小 44px；sticky 正常；關 JS 可用；`<picture>` 依寬度取 variant |
| 快取清理 | 通過 | 20 組不同查詢 56 張 ≤64；`MAX_CACHED_IMAGES=4` 實例產生 6 組後只剩 4 張且最新圖 200 |
| 404/5xx | 通過 | 本輪 118 次頁面/靜態請求：0 個 5xx、0 個圖片 404（僅 2 個 favicon 404） |
| 開發測試 | 通過 | 單元 67 passed、整合 5 passed（皆由我重跑） |

---

## 4. 殘留與新發現（皆非阻斷）

### R1（低）sticky 對齊用寫死 268px，窄螢幕會遮住狀態徽章

- **重現**：在 320×568 開 `/?city=Taipei&days=5`，捲動後送出表單。
- **實測**：控制列高 291.5px、`#result` top 268.1、徽章 top 282.1 → **徽章被遮 9.4px**；360/375/390/414 則是卡片頂緣被遮 2.7px（徽章可見）。
- **定位**：前端。[index.html](file:///workspace/weather_dashboard-cyga5g77/app/templates/index.html#L410-L416) `#result { scroll-margin-top: 268px; }`，未隨控制列實際高度（會因換行變高）調整。
- **建議**：加大到覆蓋最窄寬度（例如 300px），或改用 `scroll-padding-top`＋固定高度控制列，避免寫死單一值。

### R2（低）手機圖例字級 11.43 CSS px，低於 12.7

- **實測**：mobile variant `legend=8pt`（`tick_size-2`）→ 11.43 CSS px；資料標註 10pt → 12.70（剛好達標），tick 13.97、axis 15.24、title 17.78。
- **影響**：3 市雙線時圖例有 6 條，11.43px 在 375px 仍可讀但偏小。
- **建議**：圖例字級改為 `tick_size-1` 或將圖例改為兩列大字。

### R3（待確認）「只打一次上游」的語意

- 首次失敗仍是 **3 次 CONNECT**（即請求層的 2 次重試設計，1.53 秒），冷卻只保證「後續請求」不再打上游（0 次）。若驗收要求「單次失敗總共只打 1 次」，需調整 `MAX_RETRIES` 或 failure 路徑；若指的是「斷網期間不重複打」，則已達成。

### R4（沿用前次觀察，未在本次修復範圍）

- TTL 顯示以分鐘取整（非預設的極短 TTL 會顯示「1 分鐘」）。
- 洞察「隔日變化」以列序計算（API 契約已排序，正常資料無影響）。
- 桌機圖例採 `loc="best"` 置於圖內，這是原設計；已確認不遮住任何標註。

---

## 5. 服務與重跑

- 執行中：**<http://127.0.0.1:5000/>**
- 首頁：<http://127.0.0.1:5000/>
- 三市 7 天雙線：<http://127.0.0.1:5000/?city=Taipei&city=Kaohsiung&city=Taichung&days=7&mode=both>
- 手機 variant：<http://127.0.0.1:5000/?city=Kaohsiung&days=3&variant=mobile>

```bash
cd /workspace/weather_dashboard-cyga5g77/app
/tmp/venv-app/bin/python -m pytest tests -q                                  # 67 passed
WEATHER_BASE_URL=http://127.0.0.1:5000 /tmp/venv-app/bin/python -m pytest test_app.py -q   # 5 passed
```

本次使用的腳本（[qa_verification](computer:///workspace/weather_dashboard-cyga5g77/qa_verification)）：
`check_http.py`（30）、`check_degrade.py`（7）、`check_prune.py`（2）、`check_data_layer.py`（30）、`check_insights.py`（15）、`check_fonts.py`（4）、`check_extra.py`（8）、`check_ui.py`（14）、`check_cooldown.py`（6，需 `WEATHER_RETRY_COOLDOWN_SECONDS=8` 實例＋代理）、`check_annotations.py`（20）。

> 說明：為驗證冷卻與降級，我另起 5001 實例（`WEATHER_CACHE_TTL_SECONDS` / `WEATHER_RETRY_COOLDOWN_SECONDS` / 代理），不影響 5000 上的交付服務。
