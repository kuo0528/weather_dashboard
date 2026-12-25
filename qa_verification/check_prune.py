"""static/ 清理策略驗收：以 WEATHER_MAX_CACHED_IMAGES=4 的實例產生 6 組查詢。"""
import os
import sys

import requests

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5001"
STATIC = sys.argv[2] if len(sys.argv) > 2 else "/tmp/app_degrade/static"

combos = [("Taipei", 1), ("Taichung", 2), ("Tainan", 3), ("Hualien", 2), ("Yilan", 5), ("Keelung", 6)]
for city, days in combos:
    resp = requests.get(BASE + "/", params={"city": city, "days": days}, timeout=90)
    assert resp.status_code == 200, resp.status_code

files = sorted(n for n in os.listdir(STATIC) if n.startswith("forecast_") and n.endswith(".png"))
print("PNG 檔案數:", len(files))
print("\n".join(files))
ok = len(files) <= 4
print("PASS" if ok else "FAIL", "清理上限 4 生效" if ok else "超過上限")

# 被引用中的最新頁面，圖片仍可取得
resp = requests.get(BASE + "/", params={"city": "Keelung", "days": 6}, timeout=90)
import re
src = re.search(r'<img src="([^"]+)"', resp.text).group(1)
head = requests.get(BASE + src.split("?")[0], timeout=30)
print("最新引用圖 HTTP:", head.status_code, src)
print("PASS" if head.status_code == 200 else "FAIL", "清理後最新圖仍可讀")
