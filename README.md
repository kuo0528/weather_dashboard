# Taiwan Weather Dashboard 台灣各縣市氣溫預報儀表板

這是一個基於 Python Flask 的網頁應用程式，能夠串接 Open-Meteo API 獲取台灣各縣市未來 1-7 天的氣溫預報，並以動態折線圖呈現。

## 功能特點
- **多縣市支援**：內建台灣 12 個主要縣市座標。
- **自定義天數**：可選擇顯示未來 1 至 7 天的氣溫。
- **動態視覺化**：使用 Matplotlib 產生精美的氣溫趨勢圖，並解決中文顯示問題。
- **自動化更新**：點擊網頁按鈕即可即時刷新最新氣象數據。

## 安裝與執行

### 1. 複製專案
```bash
git clone <your-repo-url>
cd weather_dashboard
```

### 2. 安裝依賴套件
建議使用虛擬環境。
```bash
pip install -r requirements.txt
```

### 3. 啟動伺服器
```bash
python app.py
```
啟動後在瀏覽器訪問 `http://127.0.0.1:5000`。

## 技術棧
- **Backend**: Python, Flask
- **Data**: Pandas, Requests
- **Visualization**: Matplotlib
- **API**: Open-Meteo

## 專案結構
- `app.py`: Flask 網頁主程式
- `weather_fetcher.py`: 負責資料抓取與繪圖的邏輯模組
- `templates/`: HTML 模板
- `static/`: 靜態資源（存放生成的圖表）
- `requirements.txt`: 專案依賴清單
