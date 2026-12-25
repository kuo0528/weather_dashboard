"""降級驗收（HTTP 層）：用可切換失敗的代理模擬 Open-Meteo 掛掉。

用法：python check_degrade.py http://127.0.0.1:5001
前置：app 以 WEATHER_CACHE_TTL_SECONDS=2、HTTPS_PROXY=http://127.0.0.1:8899 啟動
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

import requests

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5001"
FAIL = "/tmp/verify/fail.flag"
RESULTS = []


def check(item, expectation, observed, ok):
    RESULTS.append({"item": item, "expectation": expectation, "observed": observed,
                    "verdict": "PASS" if ok else "FAIL"})
    print(("PASS " if ok else "FAIL ") + item + " | " + str(observed)[:400])


def meta(text):
    out = {}
    out["status"] = (re.search(r'data-status="([^"]*)"', text) or [None, None])[1]
    out["badge"] = (re.search(r'class="status__badge">([^<]*)<', text) or [None, None])[1]
    out["img"] = (re.search(r'<img src="([^"]+)"', text) or [None, None])[1]
    out["detail"] = re.sub("<[^>]+>", "", (re.search(r'class="status__detail">(.*?)</p>', text, re.S) or [None, ""])[1]).strip()
    out["fetched"] = (re.search(r"資料時間 ([\d\-: ]+)", text) or [None, None])[1]
    out["missing"] = re.findall(r'class="status__missing">.*?<li>(.*?)</li>', text, re.S)
    out["error_block"] = "資料取得失敗</h2>" in text
    out["retry"] = ("重新嘗試" in text) or ("立即更新" in text)
    out["notices"] = re.findall(r"<li>(.*?)</li>", text, re.S)[:3]
    return out


def get(**params):
    t0 = time.time()
    resp = requests.get(BASE + "/", params=params, timeout=90)
    return resp, time.time() - t0


def fetches(city, days):
    try:
        text = open("/tmp/verify/app5001.log", encoding="utf-8", errors="replace").read()
    except FileNotFoundError:
        return -1
    return len([ln for ln in text.splitlines() if "呼叫 Open-Meteo" in ln and city in ln and f"days={days}" in ln])


# ---- 1. 先取得一份正常資料 -------------------------------------------------
if os.path.exists(FAIL):
    os.remove(FAIL)
r, dt = get(city="Taitung", days=3)
m = meta(r.text)
check("G1 正常抓取（代理放行）", "200 + fresh + 有圖",
      {"code": r.status_code, "state": m["status"], "badge": m["badge"], "img": m["img"], "elapsed": round(dt, 2)},
      r.status_code == 200 and m["status"] == "fresh" and m["img"] and m["fetched"])
first_img, first_fetched = m["img"], m["fetched"]

# ---- 2. 快取過期（TTL=2s）但 API 仍正常 → 重新抓取 -------------------------
time.sleep(3)
r, dt = get(city="Taitung", days=3)
m = meta(r.text)
check("G2 TTL 過期後自動重新抓取", "state=fresh、重新打 API、圖檔 stamp 更新",
      {"state": m["status"], "stamp_before": first_img, "stamp_after": m["img"],
       "fetches": fetches("Taitung", 3), "elapsed": round(dt, 2)},
      r.status_code == 200 and m["status"] == "fresh" and m["img"] != first_img and fetches("Taitung", 3) >= 2)
last_fetched = m["fetched"]
last_img = m["img"]

# ---- 3. 過期 + API 失敗 → 顯示舊圖並標非最新 -------------------------------
open(FAIL, "w").close()
time.sleep(3)
r, dt = get(city="Taitung", days=3)
m = meta(r.text)
check("G3 過期 + API 失敗：降級顯示舊圖", "200、state=stale、舊圖仍在、明寫非最新與資料時間",
      {"code": r.status_code, "state": m["status"], "badge": m["badge"], "detail": m["detail"],
       "img": m["img"], "elapsed": round(dt, 2)},
      r.status_code == 200 and m["status"] == "stale" and m["badge"] == "非最新資料"
      and m["img"] == last_img and "非最新" in (m["detail"] or "")
      and (last_fetched or "") in (m["detail"] or ""))
check("G4 降級時有重試入口", "頁面含重新嘗試/立即更新連結",
      {"retry": m["retry"]}, m["retry"])
check("G5 失敗重試節奏（2 次退避，約 1.5s 以上）", "elapsed ≥ 1.5s 代表真的重試 2 次",
      {"elapsed": round(dt, 2)}, dt >= 1.5)

# ---- 4. 完全沒有快取 + API 失敗 → 錯誤頁，不 500、不破圖 --------------------
r, dt = get(city="Yilan", days=2)
m = meta(r.text)
check("G6 無快取 + API 失敗：錯誤頁而非 500", "200、state=error、無 <img>、有錯誤區塊與重試",
      {"code": r.status_code, "state": m["status"], "img": m["img"], "error_block": m["error_block"],
       "retry": m["retry"], "detail": m["detail"]},
      r.status_code == 200 and m["status"] == "error" and m["img"] is None
      and m["error_block"] and m["retry"])

# ---- 5. 恢復後 refresh=1 立即更新 -----------------------------------------
os.remove(FAIL)
r, dt = get(city="Yilan", days=2, refresh=1)
m = meta(r.text)
check("G7 API 恢復後立即更新", "state=fresh、有圖、資料時間存在",
      {"state": m["status"], "img": m["img"], "fetched": m["fetched"]},
      r.status_code == 200 and m["status"] == "fresh" and m["img"] and m["fetched"])

json.dump(RESULTS, open("/tmp/verify/results_degrade.json", "w"), ensure_ascii=False, indent=2)
print("\nTOTAL", len(RESULTS), "FAIL", sum(1 for x in RESULTS if x["verdict"] == "FAIL"))
