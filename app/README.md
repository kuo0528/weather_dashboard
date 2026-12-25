# Taiwan Weather Dashboard 台灣各縣市氣溫預報儀表板

以 Flask 封裝的台灣 12 縣市氣溫預報看板：向 Open-Meteo 免費 API（免 Key）取得逐日高低溫，
用 Pandas 整理、Matplotlib 產生折線圖 PNG，單頁 GET 表單即可切換縣市與 1–7 天預報。
定位不變：**查詢即出圖、唯讀、免登入、無 JS 也能用**。

## 功能特點（v1.1 – v1.5）

- **多縣市支援**：內建台灣 12 個主要縣市座標，單選看單市趨勢。
- **自訂天數**：1–7 天；只接受 ASCII 整數（`1_0`、全形 `１`、阿拉伯 `٣` 一律視為非法並回退預設 5），
  超出 1–7 的整數夾回邊界，兩者都會在頁面提示，不會 500。
- **中文字型 fallback**：依序探測 `Microsoft JhengHei` → `Noto Sans CJK TC/SC/JP` → `Noto Sans TC`
  → `WenQuanYi` 等，Linux 容器不再出現方框；圖表文案（標題、軸、圖例）全部中文化。
- **請求硬化**：connect 3s / read 8s 分離 timeout；僅對 429、5xx、連線錯誤重試（上限 2 次、指數退避）；
  錯誤分類成逾時／連線／HTTP／資料格式，回給頁面顯示。
- **快取與狀態列**：資料快取 15 分鐘，狀態列區分「最新抓取／快取命中／非最新資料」，
  並顯示資料時間、效期與失敗原因；`重新整理` 或「立即更新」按鈕可強制重抓。
- **失敗冷卻**：同一組參數抓取失敗後 30 秒內不再重試（含手動更新），避免斷網時每個請求都打 3 次上游。
- **多市疊圖比較（2–3 市）**：預設台北 vs 高雄；顏色固定對應城市（色盲友善 + 不同 marker），
  ≥2 市時只標各市極值，圖下方給一句「本週最大單日高溫差」結論。
- **一週洞察**：最熱日、最冷日、單日最大日夜溫差、隔日升降溫（上限 4 句，純伺服器端渲染）。
- **行動端**：< 768px 控制列縱向堆疊並 sticky、觸控目標 ≥ 44px；另備 375px 寬可讀的
  `mobile` 圖表 variant（不靠 CSS 縮放），並在圖上方提供今日高／低溫摘要卡。

## 安裝與執行

### 1. 安裝依賴

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 安裝中文字型（Linux 必做）

圖表中文（含 `°C`）需要系統字型，否則會顯示方框：

```bash
sudo apt-get install -y fonts-noto-cjk        # Debian/Ubuntu
fc-list :lang=zh                              # 應可看到 Noto Sans CJK
```

`fonts-noto-cjk` 是 `.ttc` 集合檔，matplotlib 只會註冊第一個 face（本環境實測為 `Noto Sans CJK JP`），
該 face 仍涵蓋繁體中文字形，因此程式會直接採用它；若系統另裝 `Noto Sans TC`、`PingFang TC` 等
單一語系字型，fallback 鏈會優先選到它們。容器沒有 root 時，可把字型檔放到
`/usr/share/fonts` 或 `~/.fonts` 後執行 `fc-cache -f`。

### 3. 啟動

```bash
python app.py                      # http://127.0.0.1:5000
WEATHER_PORT=8080 python app.py    # 換埠
WEATHER_DEBUG=1 python app.py      # 開發時開 debug（預設關閉）
```

可用環境變數：

| 變數 | 預設 | 說明 |
| --- | --- | --- |
| `WEATHER_HOST` | `127.0.0.1` | 綁定位址 |
| `WEATHER_PORT` / `PORT` | `5000` | 連接埠 |
| `WEATHER_DEBUG` | 關 | `1/true/yes` 開啟 Flask debug |
| `WEATHER_CACHE_TTL_SECONDS` | `900` | 資料快取 TTL（15 分鐘） |
| `WEATHER_MAX_CACHED_IMAGES` | `64` | `static/` 內 PNG 保留上限（超過依 mtime 刪最舊） |
| `WEATHER_RETRY_COOLDOWN_SECONDS` | `30` | 抓取失敗後的冷卻秒數（冷卻期內不再重試上游） |

## 快取與新鮮度契約

- 快取鍵：資料為 `(city(ies), days)`，圖檔為 `(city(ies), days, mode, variant)`。
  因此同一組縣市天數在 15 分鐘內重複瀏覽**不會**再呼叫 Open-Meteo，也不會重繪 PNG。
- **TTL 選 15 分鐘的理由**：Open-Meteo 是數值模型預報，短時間內重複查詢不會有新資料；
  TTL 太長會讓「預報」失去意義，太短則等於沒有快取。15 分鐘是保守起點，可用環境變數調整。
- 狀態列三態：`最新抓取` / `快取命中（有效期內）` / `非最新資料`（過期且抓取失敗時顯示舊圖 + 明寫資料時間）。
  若連舊資料都沒有，只顯示「資料取得失敗」與重試入口，不猜測、不顯示破圖。
- **重啟服務即清空快取**（並刪除 `static/forecast_*.png`），首次載入會回到「全新抓取」，此為預期行為。
- 快取為**單進程記憶體**：多 worker（gunicorn）下會各自不一致，升級路徑是改檔案快取或外部快取（Redis）。
- 併發：同一 `(city(ies), days)` 的冷啟動請求會排隊（single-flight），避免一次湧入打出多次 API。
- 失敗冷卻：抓取失敗後 30 秒內（含手動「立即更新」）不再重試，狀態列會寫「N 秒後才會再嘗試」；
  斷網時不會每個請求都重試 3 次。
- 表單送出後會帶 `#result` 錨點回到狀態列，不會跳回頁首。

## 多縣市比較

- 最多 3 市，重複選擇自動去重，超過上限取前 3 並提示；縣市順序會正規化，
  `[台北,高雄]` 與 `[高雄,台北]` 命中同一快取、同一張圖。
- 預設模式：單市 `最高＋最低溫`、多市 `只看最高溫`（多市雙線可在表單切回）。
- 顏色固定對應城市（不隨選擇順序改變），Okabe-Ito 色系 + 不同 marker 輔助色盲辨識。
- ≥2 市時關閉逐日數值標註，只標各市極值；最擁擠的情境（手機 + 3 市 + 雙線）只標高溫極值、
  圖例移到圖下方，確保 375px 可讀。
- 圖下方輸出一句跨市結論（例：`本週最大單日高溫差 7.5°C（12/25 高雄市 28.1°C / 台北市 20.6°C）`），
  與單市洞察條互斥，不會同時出現。

## 行動端與 variant

- `variant=auto`（預設）：同時產生 `desktop`（1000×600）與 `mobile`（600×624，高密度小圖）兩張 PNG，
  由 `<picture>` + `media="(max-width: 767px)"` 依螢幕寬度挑選。手機圖字級換算後約 12.7 CSS px
  （圖例與資料標註同為 10pt），圖例置於圖外下方、依實際量測高度讓位，不裁切也不遮資料。
- `variant=desktop|mobile`：明確指定單一 variant（可貼連結重現同一張圖、方便截圖比對）。
- 不採用 UA 判斷，避免 URL 無法重現畫面。
- 圖片 `alt` 文字包含縣市、天數與資料時間，關閉圖片載入時仍可讀。
- 行動端送出表單後以 `/#result` 錨點停在結果區；`scroll-margin-top` 取控制列**實際量測高度**
  （`--controls-height`，由 12 行內嵌 JS 同步），無 JS 時退回保守值 306px，320–414px 皆不遮擋。

## 測試

```bash
# 單元/路由測試：免網路、免啟動服務（monkeypatch 假 API）
python -m pytest tests -q

# 整合測試：需先啟動服務（預設 127.0.0.1:5000）
python app.py &
python -m pytest test_app.py -q
```

- `tests/test_insights.py`：洞察文案（含 null、單日、全 null）。
- `tests/test_comparison.py`：跨市差異計算。
- `tests/test_weather_fetcher.py`：timeout / 重試 / 錯誤分類 / 繪圖輸出。
- `tests/test_app_unit.py`：參數白名單、快取、降級、多市上限與去重、variant、清理策略、併發。
- `test_app.py`：對執行中服務的整合測試（語意層斷言，不依賴 `selected` 字串位置）。

## 專案結構

```
app.py                  Flask 入口：參數白名單、快取、狀態列、圖片清理
weather_fetcher.py      資料層與繪圖層：timeout/重試/錯誤分類、字型 fallback、單市/多市繪圖
insights.py             純函式：一週洞察與跨市差異（不碰 Flask/網路）
templates/index.html    單模板頁面（響應式、無 JS 亦可操作）
static/                 執行時產生的 PNG（forecast_{city}_{days}d_{mode}_{variant}.png）
tests/                  pytest 單元/路由測試
test_app.py             對執行中服務的整合測試
```

## 已知限制

- 強依賴公網 `api.open-meteo.com`；無網路時僅能顯示既有快取（重啟後無快取可用）。
- 快取只在單進程內有效，重啟即清空；未做持久化（符合唯讀、輕量定位）。
- 部分縣市失敗時仍會寫入快取（15 分鐘內不重試該市），需按「立即更新」重抓。
- 時間硬編碼 `Asia/Taipei`；不做多語系、使用者系統、歷史資料或資料庫。
- 未提供 Dockerfile／正式 WSGI 啟動腳本，部署面另案處理。
