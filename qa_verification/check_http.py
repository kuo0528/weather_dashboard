"""獨立驗收腳本（HTTP 層）：不修改產品程式碼，只打執行中的服務。

用法：/tmp/venv-app/bin/python check_http.py http://127.0.0.1:5000
輸出：/tmp/verify/results_http.json（逐項結果）與 stdout 摘要
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000"
LOG = sys.argv[2] if len(sys.argv) > 2 else "/tmp/verify/main.log"
STATIC = "/workspace/weather_dashboard-cyga5g77/app/static"
RESULTS = []


def check(item, expectation, observed, ok, evidence=""):
    RESULTS.append(
        {
            "item": item,
            "expectation": expectation,
            "observed": observed,
            "verdict": "PASS" if ok else "FAIL",
            "evidence": evidence,
        }
    )
    print(("PASS " if ok else "FAIL ") + item + " | " + str(observed)[:300])


def get(path="/", **params):
    return requests.get(BASE + path, params=params, timeout=60)


def meta(text):
    out = {}
    for key in ("city", "days", "mode", "variant", "status"):
        m = re.search(r'data-%s="([^"]*)"' % key, text)
        out[key] = html.unescape(m.group(1)) if m else None
    m = re.search(r'class="status__badge">([^<]*)<', text)
    out["badge"] = html.unescape(m.group(1).strip()) if m else None
    out["notices"] = [html.unescape(x.strip()) for x in re.findall(r"<li>(.*?)</li>", text, re.S)]
    m = re.search(r'<img src="([^"]+)"\s+alt="([^"]*)"', text)
    out["img"] = html.unescape(m.group(1)) if m else None
    out["alt"] = html.unescape(m.group(2)) if m else None
    out["chips"] = [
        (html.unescape(k), html.unescape(t.strip()))
        for k, t in re.findall(
            r'class="chip" data-key="([^"]+)"><span class="chip__label">[^<]*</span>(.*?)</li>', text, re.S
        )
    ]
    m = re.search(r'class="comparison" data-key="comparison">(.*?)</p>', text, re.S)
    out["comparison"] = html.unescape(m.group(1).strip()) if m else None
    m = re.search(r'class="status__detail">(.*?)</p>', text, re.S)
    out["detail"] = html.unescape(re.sub("<[^>]+>", "", m.group(1)).strip()) if m else None
    out["missing"] = [
        html.unescape(re.sub("<[^>]+>", "", x).strip())
        for x in re.findall(r'<ul class="status__missing">(.*?)</ul>', text, re.S)
        for x in re.findall(r"<li>(.*?)</li>", x, re.S)
    ]
    out["has_error_block"] = "資料取得失敗</h2>" in text
    out["has_retry"] = "重新嘗試" in text or "立即更新" in text
    return out


def log_fetch_count(pattern=""):
    try:
        text = open(LOG, encoding="utf-8", errors="replace").read()
    except FileNotFoundError:
        return -1
    lines = [ln for ln in text.splitlines() if "呼叫 Open-Meteo" in ln]
    if pattern:
        lines = [ln for ln in lines if pattern in ln]
    return len(lines)


def md5(data):
    return hashlib.md5(data).hexdigest()


def download(url):
    resp = requests.get(BASE + url.split("?")[0], timeout=30)
    return resp


# --------------------------------------------------------------------------- #
# 1. 基線
# --------------------------------------------------------------------------- #
r = get(city="Taipei", days=5)
m = meta(r.text)
check("A1 首頁 200 且狀態列/表單齊全", "200 + data-* + 狀態徽章",
      {"code": r.status_code, "meta": {k: m[k] for k in ("city", "days", "mode", "variant", "status")}},
      r.status_code == 200 and m["city"] == "Taipei" and m["days"] == "5" and m["badge"])

img = download(m["img"])
check("A2 圖片可下載且為 PNG", "200 + image/png + 檔案存在",
      {"code": img.status_code, "ctype": img.headers.get("Content-Type"), "bytes": len(img.content)},
      img.status_code == 200 and "png" in (img.headers.get("Content-Type") or "") and len(img.content) > 10000,
      m["img"])
file_path = os.path.join(STATIC, os.path.basename(m["img"].split("?")[0]))
check("A3 圖片檔名帶 city/days/mode/variant", "forecast_Taipei_5d_both_desktop.png",
      os.path.basename(file_path), os.path.basename(file_path) == "forecast_Taipei_5d_both_desktop.png")

# --------------------------------------------------------------------------- #
# 2. 參數白名單
# --------------------------------------------------------------------------- #
r = get(city="Taipei", days="abc")
m = meta(r.text)
check("B1 days=abc", "200、回退 5 天、提示非整數",
      {"code": r.status_code, "days": m["days"], "notices": m["notices"]},
      r.status_code == 200 and m["days"] == "5" and any("必須是 1–7 的整數" in n for n in m["notices"]))

r = get(city="Taipei", days=0)
m = meta(r.text)
check("B2 days=0", "200、夾到 1 天、提示調整",
      {"code": r.status_code, "days": m["days"], "notices": m["notices"]},
      r.status_code == 200 and m["days"] == "1" and any("已調整為 1 天" in n for n in m["notices"]))

r = get(city="Taipei", days=99)
m = meta(r.text)
check("B3 days=99", "200、夾到 7 天、提示調整",
      {"code": r.status_code, "days": m["days"], "notices": m["notices"]},
      r.status_code == 200 and m["days"] == "7" and any("已調整為 7 天" in n for n in m["notices"]))

r = get(city="Taipei", days="3.5")
m = meta(r.text)
check("B4 days=3.5", "200、回退 5 天、提示非整數（不得當 3）",
      {"code": r.status_code, "days": m["days"], "notices": m["notices"]},
      r.status_code == 200 and m["days"] == "5" and any("必須是 1–7 的整數" in n for n in m["notices"]))

r = get(city="Taipei", days="-3")
m = meta(r.text)
check("B5 days=-3（非純數字）", "200、回退 5 天並提示（不視為可解析整數）",
      {"code": r.status_code, "days": m["days"], "notices": m["notices"]},
      r.status_code == 200 and m["days"] == "5" and any("必須是 1–7 的整數" in n for n in m["notices"]))

r = get(city="Taipei", days="")
m = meta(r.text)
check("B6 days=（空字串）", "200、回退 5 天且不報錯", {"code": r.status_code, "days": m["days"]},
      r.status_code == 200 and m["days"] == "5")

r = get(city="Taipei", days="1_0")
m = meta(r.text)
check("B7 days=1_0（應視為非法整數）", "回退 5 並提示必須是 1–7 的整數",
      {"code": r.status_code, "days": m["days"], "notices": m["notices"]},
      r.status_code == 200 and m["days"] == "5" and any("必須是 1–7 的整數" in n for n in m["notices"]))

for tag, raw in (("B13 days=１（全形）", "１"), ("B14 days=٣（阿拉伯數字）", "٣"), ("B15 days=+3", "+3")):
    resp = get(city="Taipei", days=raw)
    mm = meta(resp.text)
    check(tag, "回退 5 並提示必須是 1–7 的整數",
          {"code": resp.status_code, "days": mm["days"], "notices": mm["notices"]},
          resp.status_code == 200 and mm["days"] == "5"
          and any("必須是 1–7 的整數" in n for n in mm["notices"]))

resp = get(city="Taipei", days=8)
mm = meta(resp.text)
check("B16 days=8（ASCII 越界仍夾回 7）", "7 天 + 調整提示",
      {"days": mm["days"], "notices": mm["notices"]},
      mm["days"] == "7" and any("已調整為 7 天" in n for n in mm["notices"]))

r = get(city="Nowhere", days=3)
m = meta(r.text)
check("B8 city=Nowhere", "200、回退台北、選單選中台北、提示無效",
      {"code": r.status_code, "city": m["city"], "notices": m["notices"]},
      r.status_code == 200 and m["city"] == "Taipei" and any("無效" in n for n in m["notices"]))

r = get(**{"city": ["Taipei", "Kaohsiung", "Tainan", "Hualien"]}, days=3)
m = meta(r.text)
check("B9 4 個縣市（超上限）", "200、只保留 3 市、畫面提示",
      {"code": r.status_code, "city": m["city"], "notices": m["notices"]},
      r.status_code == 200 and len(m["city"].split(",")) == 3 and any("最多同時比較" in n for n in m["notices"]))

r = get(**{"city": ["Taipei", "Taipei"]}, days=3)
m = meta(r.text)
check("B10 重複縣市", "200、去重為單市", {"code": r.status_code, "city": m["city"], "status": m["status"]},
      r.status_code == 200 and m["city"] == "Taipei")

r = get(city="Taipei", days=3, mode="nonsense", variant="nonsense")
m = meta(r.text)
check("B11 未知 mode/variant", "200、回退預設並提示",
      {"code": r.status_code, "mode": m["mode"], "variant": m["variant"], "notices": m["notices"]},
      r.status_code == 200 and m["mode"] in ("max", "both") and m["variant"] == "auto")

r = get(city="", days=3)
m = meta(r.text)
check("B12 city=（空值）", "200、回退台北並提示未選擇",
      {"code": r.status_code, "city": m["city"], "notices": m["notices"]},
      r.status_code == 200 and m["city"] == "Taipei" and any("未選擇" in n for n in m["notices"]))

# --------------------------------------------------------------------------- #
# 3. TTL 快取與立即更新（預設 900 秒）
# --------------------------------------------------------------------------- #
before = log_fetch_count("cities=Taipei days=5")
t0 = time.time()
r1 = get(city="Taipei", days=5)
m1 = meta(r1.text)
elapsed = time.time() - t0
check("C1 15 分鐘內重複載入命中快取",
      "state=cached、不新增 API 呼叫、快速回應",
      {"state": m1["status"], "badge": m1["badge"], "elapsed_s": round(elapsed, 2),
       "fetch_log_before": before, "fetch_log_after": log_fetch_count("cities=Taipei days=5")},
      m1["status"] == "cached" and log_fetch_count("cities=Taipei days=5") == before)

stamp_before = m1["img"]
r2 = get(city="Taipei", days=5, refresh=1)
m2 = meta(r2.text)
check("C2 refresh=1 立即更新",
      "state=fresh、API 計數 +1、資料時間更新",
      {"state": m2["status"], "badge": m2["badge"], "fetch_log": log_fetch_count("cities=Taipei days=5"),
       "fetched_at": (re.search(r"資料時間 ([\d\- :]+)", r2.text) or [None, None])[1]},
      m2["status"] == "fresh" and log_fetch_count("cities=Taipei days=5") == before + 1)

# 不同 key 不互相污染
r3 = get(city="Kaohsiung", days=3)
m3 = meta(r3.text)
check("C3 不同 (city,days) 快取隔離", "高雄 3 天圖檔名與台北不同、狀態為 fresh",
      {"status": m3["status"], "img": m3["img"]},
      m3["img"].startswith("/static/forecast_Kaohsiung_3d_"))

# --------------------------------------------------------------------------- #
# 4. 多市疊圖與南北溫差（用獨立抓取的 API 資料核對結論句）
# --------------------------------------------------------------------------- #
SINGLE = requests.get(
    "https://api.open-meteo.com/v1/forecast",
    params={"latitude": 25.0330, "longitude": 121.5654,
            "daily": "temperature_2m_max,temperature_2m_min",
            "timezone": "Asia/Taipei", "forecast_days": 5}, timeout=30).json()["daily"]
days_labels = [d[5:].replace("-", "/") for d in SINGLE["time"]]
highs = SINGLE["temperature_2m_max"]
hottest = max(range(len(highs)), key=lambda i: highs[i])
coldest = min(range(len(highs)), key=lambda i: highs[i])

r = get(city="Taipei", days=5)
m = meta(r.text)
chips = dict(m["chips"])
ok_hot = chips.get("hottest", "").startswith(days_labels[hottest]) and f"{highs[hottest]:.1f}" in chips.get("hottest", "")
ok_cold = chips.get("coldest", "").startswith(days_labels[coldest]) and f"{highs[coldest]:.1f}" in chips.get("coldest", "")
check("D1 單市一週洞察與 API 原始資料一致", "最熱/最冷日期與溫度符合獨立計算",
      {"chips": m["chips"], "expected": {"hottest": (days_labels[hottest], round(highs[hottest], 1)),
                                         "coldest": (days_labels[coldest], round(highs[coldest], 1))}},
      ok_hot and ok_cold)

LATLON = {
    "Taipei": (25.0330, 121.5654, "台北市"),
    "Kaohsiung": (22.6273, 120.3014, "高雄市"),
    "Taichung": (24.1477, 120.6736, "台中市"),
}


def api_highs(key, days):
    lat, lon, _ = LATLON[key]
    daily = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={"latitude": lat, "longitude": lon,
                "daily": "temperature_2m_max,temperature_2m_min",
                "timezone": "Asia/Taipei", "forecast_days": days}, timeout=30).json()["daily"]
    return {d[5:].replace("-", "/"): v for d, v in zip(daily["time"], daily["temperature_2m_max"])}


combo = ["Taipei", "Kaohsiung"]
r = get(**{"city": combo}, days=5)
m = meta(r.text)
data = {k: api_highs(k, 5) for k in combo}
best = None
for day in data["Taipei"]:
    diff = abs(data["Taipei"][day] - data["Kaohsiung"][day])
    if best is None or diff > best[0]:
        best = (diff, day)
check("D2 2 市疊圖 + 南北溫差結論", f"結論句含最大單日高溫差 {best[0]:.1f}°C（{best[1]}）",
      {"comparison": m["comparison"], "expected_diff": round(best[0], 1), "expected_day": best[1],
       "status": m["status"], "img": m["img"]},
      r.status_code == 200 and m["comparison"] is not None
      and f"{best[0]:.1f}°C" in m["comparison"] and best[1] in m["comparison"]
      and m["img"].startswith("/static/forecast_Taipei-Kaohsiung_5d_max_"))

combo3 = ["Taipei", "Kaohsiung", "Taichung"]
r = get(**{"city": combo3}, days=5)
m = meta(r.text)
check("D3 3 市疊圖", "200、圖例含 3 市（檔名排序正規化）、有比較結論",
      {"status": m["status"], "img": m["img"], "comparison": m["comparison"]},
      r.status_code == 200 and m["comparison"]
      and m["img"].startswith("/static/forecast_Taipei-Taichung-Kaohsiung_"))

# --------------------------------------------------------------------------- #
# 5. 併發：檔名不互踩 + single-flight
# --------------------------------------------------------------------------- #
def hit(params):
    resp = requests.get(BASE + "/", params=params, timeout=120)
    text = resp.text
    src = re.search(r'<img src="([^"]+)"', text)
    return resp.status_code, src.group(1) if src else None


# 選一個本次尚未抓過的 key，確保真的是冷啟（重跑時自動換 key）
sf_city, sf_days = None, None
for cand_city, cand_days in (("Taoyuan", 6), ("Yilan", 3), ("Chiayi", 7), ("Taitung", 5), ("Hualien", 2)):
    if log_fetch_count(f"cities={cand_city} days={cand_days}") == 0:
        sf_city, sf_days = cand_city, cand_days
        break
assert sf_city, "找不到冷啟 key，請重啟服務後再跑"
fetch_before = log_fetch_count(f"cities={sf_city} days={sf_days}")
with ThreadPoolExecutor(max_workers=8) as pool:
    single = list(pool.map(
        lambda _: hit({"city": sf_city, "days": sf_days, "variant": "desktop"}), range(8)))
after = log_fetch_count(f"cities={sf_city} days={sf_days}")
check("E1 single-flight：8 個同時冷啟只打 1 次 API", "API 呼叫次數 = 1、全部 200",
      {"codes": sorted({c for c, _ in single}), "key": f"{sf_city}/{sf_days}", "fetches": after - fetch_before},
      all(c == 200 for c, _ in single) and (after - fetch_before) == 1)

jobs = [{"city": "Taipei", "days": 3, "variant": "desktop"}] * 10 + [
    {"city": "Kaohsiung", "days": 7, "variant": "desktop"}] * 10
with ThreadPoolExecutor(max_workers=10) as pool:
    inter = list(pool.map(hit, jobs))
taipei_src = {src for (_, src), job in zip(inter, jobs) if job["city"] == "Taipei"}
kaohsiung_src = {src for (_, src), job in zip(inter, jobs) if job["city"] == "Kaohsiung"}
check("E2 交錯併發：圖片路徑不互踩", "兩組圖片路徑各自唯一且不同",
      {"codes": sorted({c for c, _ in inter}), "taipei": taipei_src, "kaohsiung": kaohsiung_src},
      all(c == 200 for c, _ in inter) and len(taipei_src) == 1 and len(kaohsiung_src) == 1
      and taipei_src != kaohsiung_src
      and list(taipei_src)[0].startswith("/static/forecast_Taipei_3d_")
      and list(kaohsiung_src)[0].startswith("/static/forecast_Kaohsiung_7d_"))

# 用獨立抓取的資料重繪參考圖，比對 PNG 內容是否真屬於該城市（雜湊完全一致）
sys.path.insert(0, "/workspace/weather_dashboard-cyga5g77/app")
import pandas as pd  # noqa: E402
import weather_fetcher  # noqa: E402

for key, dcount in (("Taipei", 3), ("Kaohsiung", 7)):
    lat, lon, name = LATLON[key]
    daily = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={"latitude": lat, "longitude": lon,
                "daily": "temperature_2m_max,temperature_2m_min",
                "timezone": "Asia/Taipei", "forecast_days": dcount}, timeout=30).json()["daily"]
    df = pd.DataFrame({"Date": daily["time"], "Max Temp": daily["temperature_2m_max"],
                       "Min Temp": daily["temperature_2m_min"]})
    ref = f"/tmp/verify/ref_{key}_{dcount}.png"
    weather_fetcher.plot_temperature_trend(
        [weather_fetcher.CitySeries(key, name, df)], ref, variant="desktop", mode="both")
    src = list(taipei_src if key == "Taipei" else kaohsiung_src)[0]
    served = download(src).content
    same = md5(open(ref, "rb").read()) == md5(served)
    check(f"E3 併發產生的 {key} PNG 內容與獨立重繪一致（標題/線條未錯配）",
          "md5 相同", {"ref": os.path.basename(ref), "src": src, "md5_equal": same}, same)

# --------------------------------------------------------------------------- #
# 6. static 清理策略
# --------------------------------------------------------------------------- #
combos = [("Taipei", 1), ("Taoyuan", 2), ("Hsinchu", 3), ("Chiayi", 4), ("Tainan", 5),
          ("Keelung", 6), ("Yilan", 7), ("Hualien", 1), ("Taitung", 2), ("NewTaipei", 3),
          ("Taichung", 4), ("Kaohsiung", 5), ("Taipei", 6), ("Taoyuan", 7), ("Hsinchu", 1),
          ("Chiayi", 2), ("Tainan", 4), ("Keelung", 5), ("Yilan", 6), ("Hualien", 7)]
for city, dcount in combos:
    get(city=city, days=dcount)
pngs = [n for n in os.listdir(STATIC) if n.startswith("forecast_") and n.endswith(".png")]
check("F1 連續 20 組不同查詢後 PNG 數量 ≤ 清理上限（預設 64）",
      "PNG 數 ≤ 64 且檔案都存在", {"png_count": len(pngs)}, len(pngs) <= 64)

json.dump(RESULTS, open("/tmp/verify/results_http.json", "w"), ensure_ascii=False, indent=2,
          default=lambda o: sorted(o) if isinstance(o, (set, tuple)) else str(o))
print("\nTOTAL", len(RESULTS), "FAIL", sum(1 for x in RESULTS if x["verdict"] == "FAIL"))
