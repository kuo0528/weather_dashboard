"""整合測試：需先在本機啟動服務（預設 http://127.0.0.1:5000）。

    WEATHER_PORT=5000 python app.py &
    python -m pytest test_app.py -q      # 或 python test_app.py

斷言改為語意層（頁面上的 data-* 狀態與中文文案），不再依賴 `selected` 字串位置，
避免模板一調整就碎裂。單元測試見 tests/（免起服務、免公網）。
"""

import os
import unittest

import requests

BASE_URL = os.environ.get("WEATHER_BASE_URL", "http://127.0.0.1:5000")


class TestWeatherDashboard(unittest.TestCase):
    def test_index_page(self):
        """首頁可存取，且帶有狀態列與表單。"""
        response = requests.get(BASE_URL, timeout=30)
        self.assertEqual(response.status_code, 200)
        self.assertIn("台灣各縣市氣溫預報", response.text)
        self.assertIn("data-city=", response.text)
        self.assertIn("status__badge", response.text)

    def test_city_selection(self):
        """選定縣市與天數會反映在頁面狀態與表單選取。"""
        response = requests.get(BASE_URL, params={"city": "Taichung", "days": 3}, timeout=30)
        self.assertEqual(response.status_code, 200)
        self.assertIn('data-city="Taichung"', response.text)
        self.assertIn('data-days="3"', response.text)
        self.assertIn("台中市", response.text)
        # 被選中的縣市 checkbox 應為 checked
        self.assertRegex(response.text, r'value="Taichung"\s+checked')

    def test_invalid_days_limit(self):
        """天數超出 1–7 時會被夾回邊界，且畫面與出圖一致。"""
        upper = requests.get(BASE_URL, params={"city": "Taipei", "days": 10}, timeout=30)
        self.assertEqual(upper.status_code, 200)
        self.assertIn('data-days="7"', upper.text)

        lower = requests.get(BASE_URL, params={"city": "Taipei", "days": 0}, timeout=30)
        self.assertEqual(lower.status_code, 200)
        self.assertIn('data-days="1"', lower.text)

    def test_non_numeric_days_falls_back(self):
        """非整數天數（含 1_0、全形數字）不得 500，回退預設 5 天並提示。"""
        for raw in ("abc", "1_0", "１"):
            response = requests.get(BASE_URL, params={"city": "Taipei", "days": raw}, timeout=30)
            self.assertEqual(response.status_code, 200)
            self.assertIn('data-days="5"', response.text)
            self.assertIn("必須是 1–7 的整數", response.text)

    def test_unknown_city_falls_back_to_taipei(self):
        """未知縣市回退台北市且選單正確選中，不 500。"""
        response = requests.get(BASE_URL, params={"city": "Nowhere", "days": 3}, timeout=30)
        self.assertEqual(response.status_code, 200)
        self.assertIn('data-city="Taipei"', response.text)
        self.assertRegex(response.text, r'value="Taipei"\s+checked')


if __name__ == "__main__":
    print("Starting Automated Tests...")
    unittest.main()
