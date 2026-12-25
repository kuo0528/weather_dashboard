# weather_dashboard v1.1–v1.5 獨立驗收報告

> 驗收者：測試工程師（獨立於開發自檢）
> 驗收日期：2026-12-25（Asia/Shanghai）
> 受測工作區：`/home/trae/weather_dashboard/app`（複製到 `/workspace/weather_dashboard-cyga5g77/app`，**產品程式碼未修改**；本工作區根目錄的 `app.py`／`weather_fetcher.py` 是 git repo 內的 v1.0 基線版本，不是本次受測對象）
> 驗收腳本與原始結果：[qa_verification](computer:///workspace/weather_dashboard-cyga5g77/qa_verification)
> 截圖與圖表證據：[evidence](computer:///workspace/weather_dashboard-cyga5g77/evidence)

---

## 0. 結論摘要

| 面向 | 結果 |
| --- | --- |
| 開發測試套件（本次自行重跑） | `pytest tests` **59 passed**；整合測試 `test_app.py` **5 passed** |
| 本次獨立驗收檢查 | **105 項**：99 通過、3 失敗、3 部分通過／有附註 |
| 明確缺陷 | **3 項**（1 中、2 低）＋5 項品質觀察、2 項文件不一致 |
| 服務狀態 | 執行中：<http://127.0.0.1:5000/>（port 5000，路徑 `/`） |

**一句話**：v1.1–v1.4 的核心驗收（字型、防護、快取、降級、併發、疊圖、洞察）在我獨立重跑下**全部成立**；未過關的都集中在 v1.5 行動端條目與輸入邊界：
1. 超長非法 `city` 會把頁面撐出水平滾動（375px 下 `scrollWidth=1791`）。
2. 表單送出後瀏覽器重回頁首（`scrollY 709 → 0`），與「送出後不跳回頁首」的驗收條目不符。
3. `days` 白名單用 `int()` 判定，`1_0` 被當 10（再夾成 7）、全形／阿拉伯數字也被接受，未回退預設 5。

---

## 1. 驗收方法（不採信自檢）

- **環境**：Python 3.13.5；以 `requirements.txt` 建立獨立 venv（flask 3.0.3 / requests 2.32.3 / pandas 2.2.3 / matplotlib 3.9.2 / pytest 8.3.3）；系統**沒有**微軟字型，只有 `Noto Sans/Serif CJK`（`fc-list :lang=zh` 可證）。
- **資料**：全程打真實 Open-Meteo API（非 mock）；另以自建「可切換失敗的 HTTPS CONNECT 代理」模擬對外服務中斷（502／連線中斷），不修改產品程式。
- **比對方式**：
  - 圖表內容以「獨立抓取 API → 用同一繪圖函式重繪參考圖 → md5 比對」驗證（先確認渲染具決定性：同輸入兩次 md5 相同）。
  - 洞察／溫差結論以手算期望值比對，容差 0.1°C。
  - 版面以 Playwright + Chrome 157 量測 `scrollWidth`、元素邊界、觸控高度、`<picture>` 實際取用的 variant。
- **請求總量**：143 次 `GET /`，狀態分布 `200×143`、`304×2`、`404×6`（全部是 `favicon.ico`）；**沒有任何 5xx，也沒有任何圖片 404**。

---

## 2. 逐項驗收結果

### v1.1 顯示與防護打底

| 驗收標準 | 結果 | 證據 |
| --- | --- | --- |
| 無微軟字型的 Linux 上，標題／圖例／`°C` 正常顯示 | **通過** | 實際字型 `Noto Sans CJK JP`（`NotoSansCJK-Regular.ttc`）；標題、軸、圖例、12 縣市名＋`°C` 逐字檢查無缺字，繪圖過程 0 筆「Glyph missing」警告；[單市桌機圖](computer:///workspace/weather_dashboard-cyga5g77/evidence/chart_single_desktop.png)、[3 市手機圖](computer:///workspace/weather_dashboard-cyga5g77/evidence/chart_multi3_mobile.png) |
| 斷網／API 不可達：`GET /` 回 200、有「資料取得失敗」與重試、無 500、不顯示他市殘圖 | **通過** | 無快取時 `state=error`、無 `<img>`、有錯誤區塊＋重新嘗試；[錯誤頁截圖](computer:///workspace/weather_dashboard-cyga5g77/evidence/ui_375_error.png) |
| `days=abc/0/99/3.5`、未知城市全部 200 且畫面一致 | **通過（不含 `1_0` 類輸入）** | `abc/3.5→5`、`0→1`、`99→7`、`-3→1`、空值→5，皆有中文提示；`Nowhere→台北` 且選單正確選中、提示無效；`3.5` 未被誤判為 3 |
| 併發 10×2 交錯請求，圖片路徑互異且內容與參數相符 | **通過** | 20 個併發請求全部 200；台北 3 天／高雄 7 天各只有一個圖片路徑；兩張 PNG 與「獨立抓取資料重繪」的參考圖 **md5 完全相同**（證明沒有錯配） |
| 20 次請求後 `static/` PNG 不超過清理上限 | **通過** | 20 組不同查詢後 56 張 ≤ 64；另以 `WEATHER_MAX_CACHED_IMAGES=4` 實例產生 6 組 → 目錄只剩 4 張，最新引用圖仍 200 |
| 既有整合測試仍綠 | **通過** | `pytest test_app.py` 5 passed（對執行中服務） |

### v1.2 資料狀態列：TTL 快取／手動刷新／誠實降級

| 驗收標準 | 結果 | 證據 |
| --- | --- | --- |
| 15 分鐘內重複載入不再呼叫 API、頁面無外部等待 | **通過** | 第二次 `state=cached`、回應 **0.01s**、server log 的 `呼叫 Open-Meteo` 行數不變；PNG 未重繪（`?v=` stamp 相同、`badge=快取命中（有效期內）`） |
| 三態可辨且不只靠顏色 | **通過** | 狀態徽章為文字：`最新抓取`／`快取命中（有效期內）`／`非最新資料`／`資料取得失敗`；[非最新截圖](computer:///workspace/weather_dashboard-cyga5g77/evidence/ui_375_stale.png) |
| 「立即更新」繞過 TTL 重抓、資料時間更新 | **通過** | `?refresh=1` → `state=fresh`、API 計數 +1、資料時間更新；重試連結保留所有參數（`/?city=…&city=…&days=5&mode=max&variant=auto&refresh=1`） |
| 過期＋API 失敗：顯示舊圖並明寫非最新與資料時間 | **通過** | `state=stale`、徽章`非最新資料`、內容「暫時無法更新（…）。以下為 2026-12-25 22:22 取得的舊資料，非最新。」、圖片沿用上次成功檔案 |
| 不同 `(city,days)` 快取互不污染 | **通過** | 高雄 3 天檔名／資料與台北 5 天不同；`[A,B]` 與 `[B,A]` 命中同一檔名且第二次不再打 API |
| 重啟清空快取、首次回「全新抓取」 | **通過** | 重啟後（未發任何請求）`static/` 為 0 張；首個請求才產生 2 張並 `state=fresh` |
| 快取鍵只接受白名單（無路徑穿越） | **通過** | 檔名固定格式 `forecast_{合法城市}_{1-7}d_{mode}_{variant}.png`；非法城市不進檔名、不進快取 |

### v1.3 多縣市疊圖（2–3 市）＋南北溫差

| 驗收標準 | 結果 | 證據 |
| --- | --- | --- |
| 單選時行為與 v1.2 一致 | **通過（結構層）** | 紅／藍雙線＋逐日標註、標題「台北市 5 日氣溫預報趨勢」；無 v1.2 基線快照，未做像素級回歸 |
| 2 市、3 市正確出圖、圖例齊全無方框 | **通過** | [3 市桌機](computer:///workspace/weather_dashboard-cyga5g77/evidence/chart_multi3_desktop.png)、[3 市手機](computer:///workspace/weather_dashboard-cyga5g77/evidence/chart_multi3_mobile.png)；圖例含「（城市）最高溫／最低溫」 |
| 4 市以上截斷為前 3、重複去重 | **通過** | 4 市 → `data-city="Taipei,Tainan,Kaohsiung"`＋提示「已保留…忽略 花蓮縣」；`city=Taipei&city=Taipei` → 單市 |
| 375px 疊圖無標註重疊、極值可讀 | **部分通過** | 手機＋3 市＋雙線的密集情境只標高溫、圖例移到下方，**標註彼此不重疊**；但最高溫極值標註會超出繪圖區、貼到標題帶（見 D4） |
| 差異結論句與圖中資料一致（容差 0.1°C） | **通過** | 頁面：「本週最大單日高溫差 7.5°C（12/25 高雄市 28.1°C / 台北市 20.6°C）」，與獨立抓取資料手算完全一致 |
| 單市失敗其餘照常出圖、HTTP 200 | **通過** | 以假 API 讓高雄失敗：HTTP 200、只有台北線圖、狀態列列出「高雄市：無法連線…」（但 alt 文案不一致，見 D5） |
| `[A,B]` 與 `[B,A]` 同一快取 | **通過** | 檔名同為 `forecast_Tainan-Keelung_4d_max_desktop.png`、第二次不再呼叫 API |

### v1.4 一週洞察結論條（純函式）

| 驗收標準 | 結果 | 證據 |
| --- | --- | --- |
| 固定人造測資（含 null）輸出符合預期、無 `nan`、不拋錯 | **通過** | 15 項手算比對全過：5 日、單日、含 null、全 null、空 DataFrame、`None`、高溫持平、`max_items` |
| `days=1` 退化正確、不出現「最熱=最冷」 | **通過** | 只回 `single_day`（「12/25 高溫 20.6°C、低溫 12.6°C」）；頁面 `days=1` 無最熱／最冷膠囊、摘要無一週走向 |
| 數字與圖表一致、日期格式與 x 軸一致 | **通過** | 頁面最熱／最冷與 API 原始資料一致；`format_day` 與圖表同為 `M/D` |
| 疊圖模式不出現單市洞察 | **通過** | 多市頁面 `chip` 數 = 0、只顯示比較結論句；單市相反（4 chips、無 comparison） |
| 關閉 JS 仍完整可見 | **通過** | 關 JS 截圖與 DOM 檢查：表單、checkbox、圖片、alt 全在；[no-JS 截圖](computer:///workspace/weather_dashboard-cyga5g77/evidence/ui_375_nojs.png) |

### v1.5 行動端（響應式／手機 variant／摘要卡）

| 驗收標準 | 結果 | 證據 |
| --- | --- | --- |
| 375×667、390×844 無水平滾動、無溢出 | **通過（常規頁面）** | 單市 375：`scrollWidth=375`；3 市 7 天 390：`scrollWidth=390`，溢出元素 0；[375 頁面](computer:///workspace/weather_dashboard-cyga5g77/evidence/ui_375_single.png)、[390 三市](computer:///workspace/weather_dashboard-cyga5g77/evidence/ui_390_multi3.png) |
| 手機 variant 在 375px 可讀、無方框 | **通過（附註偏小）** | 375 實際取用 `_mobile.png`（naturalWidth 741），文字與 `°C` 正常；但圖片實際顯示寬僅 **331px**（卡片 padding），圖例換算約 **9.4 CSS px**、極值標註約 **10.6px**（見 D6） |
| mobile／desktop 各自快取、互不覆蓋；同一 URL 兩種寬度取對應圖 | **通過** | 檔名含 variant；`variant=auto` 在 375 取 mobile（741px）、在 1280 取 desktop（1000px）；`variant=desktop` 在 375 也給 desktop（URL 可重現） |
| 單手完成、主要按鈕首屏可見、**送出後不跳回頁首** | **未通過（最後一項）** | sticky 控制列在捲動 600px 後 `top=0`、按鈕高度皆 ≥44px；但送出後 `scrollY 709 → 0`，瀏覽器回到頁首（見 D2） |
| 桌機視覺無回歸 | **通過（結構層）** | [1280 桌機頁](computer:///workspace/weather_dashboard-cyga5g77/evidence/ui_desktop_1280.png)；無 v1.4 基線可做像素比對 |
| 關閉圖片時 alt 可讀出城市／天數／資料時間 | **通過** | alt 例：「台北市 5 日氣溫預報圖，資料時間 2026-12-25 22:17（Asia/Taipei）」 |

### 資料層（v1.1 請求硬化）獨立驗證

30 項全過：`timeout=(3,8)` 分離、400 不重試、429／5xx／連線錯誤各重試 2 次後分類、壞 JSON / 缺 `daily` / 空資料 → `UpstreamPayloadError` 且不重試、null 與字串數字收斂為 NaN、陣列長度不一致截短、單市失敗不影響他市、CSV 為 `utf-8-sig`、單市／多市 × desktop／mobile × both／max 共 16 種繪圖輸出、空資料繪圖拋 `ValueError`（路由層會顯示而非 500）。

---

## 3. 可重現缺陷清單

### D1（中）超長非法縣市名稱造成頁面水平滾動，且輸入未截斷

- **重現**：375×667 開 `http://127.0.0.1:5000/?city=` 加上 200 個 `A`（或任何長字串）`&days=5`。
- **預期**：非法參數回退台北並提示；任何寬度都不出現水平滾動。
- **實際**：`document.documentElement.scrollWidth = 1791`、`clientWidth = 375`；提示列把整串輸入原樣輸出，畫面被撐寬（[截圖](computer:///workspace/weather_dashboard-cyga5g77/evidence/ui_375_long_invalid_city.png)）。
- **定位**：路由層參數提示。[app.py](file:///workspace/weather_dashboard-cyga5g77/app/app.py#L93-L103) 對 `invalid` 城市名**沒有**像 `days`／`mode`／`variant` 那樣截斷（後三者有 `[:12]`）；[index.html](file:///workspace/weather_dashboard-cyga5g77/app/templates/index.html#L178-L192) 的 `.notices` 也沒有 `word-break`。
- **建議**：與其他參數一致，`invalid` 名稱先截斷（例如 12 字）再拼接；`.notices li` 加 `overflow-wrap:anywhere`。

### D2（中）表單送出後回到頁首，未達「送出後不跳回頁首」

- **重現**：375×667 開啟 `/?city=Taipei&days=5`，捲到 `window.scrollY=709`，點「更新顯示」。
- **預期**：送出後維持閱讀位置（v1.5 驗收條目）。
- **實際**：新頁載入後 `scrollY=0`，使用者要重新捲到圖表。
- **定位**：前端／導覽行為。表單是純 GET 全頁導覽（[index.html](file:///workspace/weather_dashboard-cyga5g77/app/templates/index.html#L479-L515)），沒有任何「返回原錨點」機制；sticky 控制列只讓操作列可見，沒有保留內容位置。
- **建議**：若此條目要保留，需在表單加錨點（如 `action="/#chart"`）或提交前記錄位置（純 HTML/CSS 可先做 `#chart` 錨點）；否則應修訂驗收條目。

### D3（低）`days` 白名單用 `int()` 判定過寬：`1_0` 被當 10、全形／阿拉伯數字被接受

- **重現**：`/?city=Taipei&days=1_0` → `data-days="7"`，提示「天數僅支援 1–7 天，已調整為 7 天。」（不是「非有效整數，已改用預設 5 天」）；`days=１`（全形）→ 1、`days=٣`（阿拉伯）→ 3，且**無任何提示**。
- **預期**：非「純 ASCII 整數字串」一律視為非法 → 回退 5 並提示（計畫：`days` 非法一律回退預設 5）。
- **實際**：Python `int()` 接受底線分隔、Unicode 數字與正負號，繞過了「非法輸入」語意。
- **定位**：路由層參數解析。[app.py](file:///workspace/weather_dashboard-cyga5g77/app/app.py#L119-L131) 直接 `int(raw_days.strip())`。
- **建議**：先以 `re.fullmatch(r"[0-9]{1,4}", value)` 驗證字串，再轉 `int`。

### D4（低）圖表數值標註與線條重疊、極值標註跑出繪圖區

- **重現**：看單市 5 天桌機圖（[chart_single_desktop.png](computer:///workspace/weather_dashboard-cyga5g77/evidence/chart_single_desktop.png)）：`12/27 13.1°C`、`12/28 21.0°C` 被藍色最低溫線穿過，`12/26 12.6°C` 壓在紅線上。手機＋3 市密集情境（[chart_multi3_mobile.png](computer:///workspace/weather_dashboard-cyga5g77/evidence/chart_multi3_mobile.png)）：`28.1°C` 標註落在座標區外、貼近標題帶；同值城市的兩個極值標註幾乎相鄰。
- **預期**：標註不與線條／標題重疊。
- **實際**：固定位移（高溫 +10~11pt、低溫 -15pt）未考慮兩線距離與座標區邊界。
- **定位**：繪圖層。[weather_fetcher.py](file:///workspace/weather_dashboard-cyga5g77/app/weather_fetcher.py#L489-L523) 的 `_annotate_all` / `_annotate_extreme` 使用固定 offset；`margins(y=0.28)` 不足以容納最大值＋位移。
- **建議**：標註前檢查是否越界或落在另一條線附近，改為動態翻轉方向（上／下）或加大上方 margin。

### D5（低）單市失敗時 `alt` 與實際圖片內容不一致

- **重現**：`/?city=Taipei&city=Kaohsiung&days=3`，讓高雄 API 失敗。
- **預期**：alt 描述實際畫面（僅台北市）。
- **實際**：圖只有台北市（標題「台北市 3 日氣溫預報趨勢」），alt 卻是「台北市、高雄市 3 日氣溫對比圖，資料時間…」。
- **定位**：路由層。[app.py](file:///workspace/weather_dashboard-cyga5g77/app/app.py#L429-L435) 用 `query.cities`（請求城市）組 alt，而非 `entry.frames`（實際成功城市）。
- **影響**：關閉圖片、螢幕閱讀器、分享預覽會誤導。

---

## 4. 品質觀察（未達缺陷門檻，但建議排入待辦）

| 編號 | 觀察 | 依據 |
| --- | --- | --- |
| O1 | 手機 variant 的實際顯示寬度只有 **331–334px**（卡片 18px padding + body 10px），低於設計假設的 375px；換算圖例字級約 9.4px、極值約 10.6px，屬「可讀但吃力」 | 375 量到 `renderedWidth=331`、natural 741 → 0.447×；圖例 8pt@190dpi |
| O2 | 過期且 API 失敗時，**每個請求**都會重試 3 次（約 1.5s）且無冷卻；斷網時反覆 F5 會持續打 API | G3/G5：`elapsed≈1.52s`、每請求 3 次嘗試 |
| O3 | TTL 顯示以分鐘取整，TTL<60s 時顯示「快取有效期 1 分鐘」（僅影響非預設設定） | `WEATHER_CACHE_TTL_SECONDS=2` 的實例 |
| O4 | 洞察「隔日變化」以 DataFrame 列序計算，未按日期排序；API 契約為已排序，僅異常資料下措辭會顛倒（例：`12/25 較 12/27 升 5.0°C`） | I9 人造未排序測資 |
| O5 | 圖表字型實際選到 **Noto Sans CJK JP**（`.ttc` 只註冊第一個 face），不是 TC；無方框，但少數字形為日文變體 | `ACTIVE_FONT=Noto Sans CJK JP`、`fc-list` 有 TC 但 matplotlib 未註冊 |

---

## 5. 與開發自檢 / 已知限制不一致之處

1. **字型優先序**：README 寫「`Microsoft JhengHei` → `Noto Sans CJK TC/SC/JP`…，若另裝單一語系字型會優先採用」，但實測 `ACTIVE_FONT` 是 `Noto Sans CJK JP`——因為 `fonts-noto-cjk` 的 `.ttc` 在 matplotlib 只註冊第一個 face。**結論（無方框）成立，敘述不精確**。
2. **「375px 無水平滾動」**：自檢只涵蓋正常參數；我加上超長非法 `city` 就破功（D1），自檢的 `verification/` 截圖也沒有這個情境。
3. **「送出後不跳回頁首」**：自檢把它列為完成，但實測 `scrollY` 歸零（D2），屬**驗收條目未達**而非文件問題。
4. **測試覆蓋**：開發的 59 個單元測試對 `days` 只測 `abc/3.5/0/99/空值`（[test_app_unit.py](file:///workspace/weather_dashboard-cyga5g77/app/tests/test_app_unit.py#L137-L146)），沒有 `1_0`／Unicode 數字；也沒有超長非法 `city`、送出捲動、alt 一致性、標註碰撞的測試——三項缺陷因此全數漏網。
5. **已知限制「部分縣市失敗仍寫入快取、TTL 內不重試該市」**：屬實（第 2 次請求 `fetch_calls` 仍為 1、失敗提示持續）；但同一段程式造成的 **alt 不一致** 未列在已知限制（D5）。
6. **`test_app.py` 形態**：仍是「先起服務 + 斷言 HTML 字串」，但已改成 `data-city`／`data-days` 等語意屬性，這次模板層異動下仍全綠；計畫中「最終應被 pytest 套件取代」的技術債仍在。
7. **環境差異**：本機沒有微軟字型，正好符合 v1.1 的目標情境；`fc-list :lang=zh` 可看到 Noto Sans/Serif CJK（與自檢敘述一致）。

---

## 6. 服務與重跑方式

- 執行中服務：**<http://127.0.0.1:5000/>**（`127.0.0.1:5000`，路徑 `/`）
- 常用可重現網址：
  - 單市：<http://127.0.0.1:5000/?city=Taipei&days=5>
  - 三市疊圖：<http://127.0.0.1:5000/?city=Taipei&city=Kaohsiung&city=Taichung&days=7&mode=both>
  - 手機 variant：<http://127.0.0.1:5000/?city=Kaohsiung&days=3&variant=mobile>
  - 立即更新：<http://127.0.0.1:5000/?city=Taipei&days=5&refresh=1>
- 重跑：
  ```bash
  # 1) 單元／路由測試（免網路、免起服務）
  cd /workspace/weather_dashboard-cyga5g77/app
  /tmp/venv-app/bin/python -m pytest tests -q

  # 2) 對執行中服務的整合測試
  WEATHER_BASE_URL=http://127.0.0.1:5000 /tmp/venv-app/bin/python -m pytest test_app.py -q
  ```
- 本次驗收腳本（皆不修改產品碼）：[qa_verification](computer:///workspace/weather_dashboard-cyga5g77/qa_verification)
  - `check_http.py`（參數、快取、併發、多市，26 項）
  - `check_degrade.py` + `proxy.py`（失敗降級與 TTL，7 項；需以 `WEATHER_CACHE_TTL_SECONDS=2 HTTPS_PROXY=http://127.0.0.1:8899` 啟動另一實例）
  - `check_prune.py`（清理上限）
  - `check_data_layer.py`（請求硬化與繪圖輸出，30 項）
  - `check_insights.py`（洞察純函式，15 項）
  - `check_fonts.py`（字型與 `°C`，4 項）
  - `check_extra.py`（不重繪、順序正規化、預設模式、部分失敗，8 項）
  - `check_ui.py`（Playwright：375/390/1280、觸控、variant、no-JS、錯誤頁，13 項）
  - 原始結果：`results_http.json`、`results_degrade.json`、`results_ui.json`、`service.log`

> 備註：驗收環境的 `/workspace` 為共享掛載，跨進程讀取剛寫入的 PNG 屬性偶有延遲（`os.path.getmtime` 一時間讀不到），但不影響 HTTP 層結果（143 次請求、圖片 0 次 404）。這是環境現象，不是產品缺陷。
