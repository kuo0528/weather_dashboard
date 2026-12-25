"""失敗冷卻驗收：以代理統計 CONNECT 次數，確認冷卻期內不再打上游。

前置：5001 實例以 WEATHER_RETRY_COOLDOWN_SECONDS=8、HTTPS_PROXY=127.0.0.1:8899 啟動。
"""
from __future__ import annotations

import json
import os
import sys
import time

import requests

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5001"
FAIL = "/tmp/verify/fail.flag"
COUNT = "/tmp/verify/connect_count.txt"
RESULTS = []


def check(item, expectation, observed, ok):
    RESULTS.append({"item": item, "expectation": expectation, "observed": observed,
                    "verdict": "PASS" if ok else "FAIL"})
    print(("PASS " if ok else "FAIL ") + item + " | " + str(observed)[:400])


def attempts():
    try:
        return sum(1 for _ in open(COUNT))
    except FileNotFoundError:
        return 0


def get(**params):
    t0 = time.time()
    resp = requests.get(BASE + "/", params=params, timeout=90)
    return resp, time.time() - t0


def state(html):
    import re
    return {
        "state": (re.search(r'data-status="([^"]*)"', html) or [None, None])[1],
        "detail": re.sub("<[^>]+>", "", (re.search(r'class="status__detail">(.*?)</p>', html, re.S) or [None, ""])[1]).strip(),
    }


if os.path.exists(FAIL):
    os.remove(FAIL)

# 1) 首次失敗：3 次重試（設計值）
open(FAIL, "w").close()
time.sleep(0.5)
a0 = attempts()
r1, dt1 = get(city="Tainan", days=6)
a1 = attempts()
s1 = state(r1.text)
check("M1 首次斷網：一次請求內重試 3 次（2 次退避）", "CONNECT 增加 3、state=error",
      {"code": r1.status_code, "delta": a1 - a0, "elapsed": round(dt1, 2), **s1},
      r1.status_code == 200 and a1 - a0 == 3 and s1["state"] == "error")

# 2) 冷卻期內：不再打上游
r2, dt2 = get(city="Tainan", days=6)
a2 = attempts()
s2 = state(r2.text)
check("M2 冷卻期內重複請求：0 次上游呼叫", "CONNECT 不變、狀態列寫『秒後才會再嘗試』",
      {"delta": a2 - a1, "elapsed": round(dt2, 2), **s2},
      a2 == a1 and "秒後才會再嘗試" in s2["detail"])

# 3) 手動 refresh 也受冷卻限制
r3, _ = get(city="Tainan", days=6, refresh=1)
a3 = attempts()
check("M3 手動 refresh 仍受冷卻限制（0 次上游）", "CONNECT 不變",
      {"delta": a3 - a2, "detail": state(r3.text)["detail"]}, a3 == a2)

# 4) 冷卻是以 key 為單位：其他參數不受影響
os.remove(FAIL)
a4 = attempts()
r4, _ = get(city="Chiayi", days=6)
a5 = attempts()
check("M4 冷卻按 key 隔離：其他城市照常抓取", "CONNECT +1、state=fresh",
      {"delta": a5 - a4, **state(r4.text)},
      a5 - a4 == 1 and state(r4.text)["state"] == "fresh")

# 5) 冷卻期間上游恢復也不重試（等冷卻結束才恢復）
a6 = attempts()
r5, _ = get(city="Tainan", days=6)
a7 = attempts()
check("M5 冷卻未結束即使上游已恢復也不重試", "CONNECT 不變",
      {"delta": a7 - a6, **state(r5.text)}, a7 == a6)

# 6) 冷卻結束後恢復
time.sleep(8)
a8 = attempts()
r6, _ = get(city="Tainan", days=6)
a9 = attempts()
check("M6 冷卻結束後恢復抓取", "CONNECT +1、state=fresh",
      {"delta": a9 - a8, **state(r6.text)},
      a9 - a8 == 1 and state(r6.text)["state"] == "fresh")

json.dump(RESULTS, open("/tmp/verify/results_cooldown.json", "w"), ensure_ascii=False, indent=2)
print("\nTOTAL", len(RESULTS), "FAIL", sum(1 for x in RESULTS if x["verdict"] == "FAIL"))
