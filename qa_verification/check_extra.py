"""補充驗收：快取不重繪、順序正規化、預設模式、TTL 文案、單市失敗（in-process 假 API）。"""
from __future__ import annotations

import os
import re
import sys
import time

import pandas as pd
import requests

BASE = "http://127.0.0.1:5000"
STATIC = "/workspace/weather_dashboard_cyga5g77/app/static"
RESULTS = []


def check(item, expectation, observed, ok):
    RESULTS.append((item, expectation, observed, ok))
    print(("PASS " if ok else "FAIL ") + item + " | " + str(observed)[:400])


def meta(text):
    return {
        "city": (re.search(r'data-city="([^"]*)"', text) or [None, None])[1],
        "days": (re.search(r'data-days="([^"]*)"', text) or [None, None])[1],
        "mode": (re.search(r'data-mode="([^"]*)"', text) or [None, None])[1],
        "variant": (re.search(r'data-variant="([^"]*)"', text) or [None, None])[1],
        "img": (re.search(r'<img src="([^"]+)"', text) or [None, None])[1],
        "alt": (re.search(r'alt="([^"]*)"', text) or [None, None])[1],
        "chips": re.findall(r'class="chip" data-key="([^"]+)"', text),
        "ttl": (re.search(r"快取有效期 (\d+) 分鐘", text) or [None, None])[1],
        "trend": (re.search(r'class="summary__trend">([^<]*)<', text) or [None, None])[1],
        "missing": re.findall(r'class="status__missing">.*?<li>(.*?)</li>', text, re.S),
        "stamp": (re.search(r'\?v=(\d+)', text) or [None, None])[1],
    }


def fetch_count(city, days):
    text = open("/tmp/verify/main.log", encoding="utf-8", errors="replace").read()
    return len([ln for ln in text.splitlines() if "呼叫 Open-Meteo" in ln and city in ln and f"days={days}" in ln])


# ---- K1 快取命中不重繪 ----------------------------------------------------
r1 = requests.get(BASE + "/", params={"city": "Chiayi", "days": 6}, timeout=120)
m1 = meta(r1.text)
path = os.path.join(STATIC, os.path.basename(m1["img"].split("?")[0]))
for _ in range(20):  # 共享目錄屬性快取可能延遲，最多等 5 秒
    if os.path.exists(path):
        break
    time.sleep(0.25)
mtime1 = os.path.getmtime(path) if os.path.exists(path) else None
r2 = requests.get(BASE + "/", params={"city": "Chiayi", "days": 6}, timeout=120)
m2 = meta(r2.text)
mtime2 = os.path.getmtime(path) if os.path.exists(path) else None
img_ok = requests.get(BASE + m1["img"].split("?")[0], timeout=30).status_code
check("K1 快取命中不重繪 PNG", "檔案 mtime 與 stamp 不變",
      {"mtime_same": mtime1 == mtime2, "mtime": (mtime1, mtime2),
       "stamp_1": m1["stamp"], "stamp_2": m2["stamp"], "img_http": img_ok,
       "badge_2": re.search(r'class="status__badge">([^<]*)<', r2.text).group(1)},
      (mtime1 is None or mtime1 == mtime2) and m1["stamp"] == m2["stamp"] and img_ok == 200)

# ---- K2 順序正規化命中同一快取 --------------------------------------------
before = fetch_count("Tainan", 4)
r3 = requests.get(BASE + "/", params=[("city", "Tainan"), ("city", "Keelung"), ("days", 4)], timeout=180)
m3 = meta(r3.text)
after1 = fetch_count("Tainan", 4)
r4 = requests.get(BASE + "/", params=[("city", "Keelung"), ("city", "Tainan"), ("days", 4)], timeout=180)
m4 = meta(r4.text)
after2 = fetch_count("Tainan", 4)
check("K2 [A,B] 與 [B,A] 命中同一快取（不重打 API、同檔名）",
      "兩次圖片檔名相同、第二次不再呼叫 API",
      {"img1": m3["img"], "img2": m4["img"], "fetches": [before, after1, after2]},
      os.path.basename(m3["img"].split("?")[0]) == os.path.basename(m4["img"].split("?")[0])
      and after2 == after1)

# ---- K3 預設模式 ----------------------------------------------------------
r5 = requests.get(BASE + "/", params={"city": "Taipei", "days": 3}, timeout=120)
r6 = requests.get(BASE + "/", params=[("city", "Taipei"), ("city", "Hsinchu"), ("days", 3)], timeout=180)
check("K3 預設模式：單市 both、多市 max",
      "單市 both、多市 max",
      {"single": meta(r5.text)["mode"], "multi": meta(r6.text)["mode"]},
      meta(r5.text)["mode"] == "both" and meta(r6.text)["mode"] == "max")

# ---- K4 TTL 文案與 days=1 退化 --------------------------------------------
r7 = requests.get(BASE + "/", params={"city": "Taipei", "days": 1}, timeout=120)
m7 = meta(r7.text)
check("K4 狀態列顯示 TTL=15 分鐘", "15", m7["ttl"], m7["ttl"] == "15")
check("K5 days=1 不出現最熱/最冷洞察、摘要無一週走向",
      "chips 只有 single_day、trend 為 None",
      {"chips": m7["chips"], "trend": m7["trend"]},
      m7["chips"] == ["single_day"] and m7["trend"] is None)

# ---- K6 單市失敗（in-process 假 API） -------------------------------------
sys.path.insert(0, "/workspace/weather_dashboard-cyga5g77/app")
os.environ.setdefault("WEATHER_CACHE_TTL_SECONDS", "900")
import app as appmod  # noqa: E402
import weather_fetcher as wf  # noqa: E402

appmod.reset_runtime_state()
calls = {"n": 0}


def fake_fetch_many(targets, days, **kwargs):
    calls["n"] += 1
    frames, failures = [], {}
    for t in targets:
        if t["key"] == "Kaohsiung":
            failures[t["key"]] = "無法連線至氣象服務（Open-Meteo），請確認網路狀態"
            continue
        df = pd.DataFrame({"Date": [f"2026-12-{25+i}" for i in range(days)],
                           "Max Temp": [25.0 + i for i in range(days)],
                           "Min Temp": [15.0 + i for i in range(days)]})
        frames.append(wf.CitySeries(t["key"], t["name_tw"], df))
    return frames, failures


wf.fetch_many = fake_fetch_many
client = appmod.app.test_client()
resp = client.get("/?city=Taipei&city=Kaohsiung&days=3")
html = resp.get_data(as_text=True)
m = meta(html)
check("K6 其中一市 API 失敗：其餘照常出圖且 HTTP 200",
      "200、單市線圖、missing 顯示高雄失敗",
      {"code": resp.status_code, "img": m["img"], "missing": m["missing"], "chips": m["chips"]},
      resp.status_code == 200 and m["img"] and any("高雄市" in x for x in m["missing"]))
check("K7 部分失敗時 alt 只含實際出圖城市",
      "alt 含台北市、不含高雄市",
      {"alt": m["alt"]},
      m["alt"] is not None and "台北市" in m["alt"] and "高雄市" not in m["alt"])

resp2 = client.get("/?city=Taipei&city=Kaohsiung&days=3")
m2 = meta(resp2.get_data(as_text=True))
check("K8 已知限制：部分失敗會寫入快取，TTL 內不重試失敗市",
      "第二次請求不再呼叫 API、失敗提示仍在",
      {"fetch_calls": calls["n"], "missing": m2["missing"]},
      calls["n"] == 1 and m2["missing"])

fails = [r for r in RESULTS if not r[3]]
print("\nTOTAL", len(RESULTS), "FAIL", len(fails))
