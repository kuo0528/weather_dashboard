"""資料層獨立驗收：用假的 requests.Session 驗證 timeout、重試、錯誤分類、解析契約。"""
from __future__ import annotations

import sys

import pandas as pd
import requests

sys.path.insert(0, "/workspace/weather_dashboard-cyga5g77/app")
import weather_fetcher as wf  # noqa: E402

RESULTS = []


def check(item, expectation, observed, ok):
    RESULTS.append((item, expectation, observed, ok))
    print(("PASS " if ok else "FAIL ") + item + " | " + str(observed)[:260])


class FakeResponse:
    def __init__(self, status=200, payload=None, json_error=None):
        self.status_code = status
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise self._json_error
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.timeouts = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        self.timeouts.append(timeout)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


PAYLOAD = {"daily": {"time": ["2026-12-25", "2026-12-26"],
                     "temperature_2m_max": [20.6, 12.6],
                     "temperature_2m_min": [12.6, 10.2]}}


def run(session, **kwargs):
    return wf.fetch_weather_data(25.0, 121.0, "台北市", 2, session=session,
                                 sleep=lambda *_: None, **kwargs)


# 1. timeout 分離
s = FakeSession([FakeResponse(payload=PAYLOAD)])
df = run(s)
check("H1 成功解析 + timeout 為 (connect3, read8)", "3 次? 1 次呼叫、timeout tuple、DataFrame 正確",
      {"calls": len(s.calls), "timeout": s.timeouts[0], "df": df.to_dict("list")},
      len(s.calls) == 1 and s.timeouts[0] == (wf.CONNECT_TIMEOUT, wf.READ_TIMEOUT)
      and list(df["Max Temp"]) == [20.6, 12.6])

# 2. 400 不重試
s = FakeSession([FakeResponse(status=400)])
try:
    run(s)
    err = None
except wf.WeatherFetchError as exc:
    err = exc
check("H2 HTTP 400 不重試", "只呼叫 1 次、拋 UpstreamStatusError(reason=http)",
      {"calls": len(s.calls), "err": type(err).__name__, "reason": getattr(err, "reason", None),
       "msg": getattr(err, "user_message", None)},
      len(s.calls) == 1 and isinstance(err, wf.UpstreamStatusError))

# 3. 429 重試 2 次後失敗
s = FakeSession([FakeResponse(status=429)] * 3)
try:
    run(s)
    err = None
except wf.WeatherFetchError as exc:
    err = exc
check("H3 HTTP 429 重試 2 次（共 3 次）", "calls=3、429 專屬文案",
      {"calls": len(s.calls), "msg": getattr(err, "user_message", None)},
      len(s.calls) == 3 and isinstance(err, wf.UpstreamStatusError) and "429" in err.user_message)

# 4. 5xx 重試後成功
s = FakeSession([FakeResponse(status=503), FakeResponse(payload=PAYLOAD)])
df = run(s)
check("H4 5xx 重試後成功", "calls=2、回傳資料",
      {"calls": len(s.calls), "rows": len(df)}, len(s.calls) == 2 and len(df) == 2)

# 5. 連線錯誤分類 + 重試次數
s = FakeSession([requests.ConnectionError("boom")] * 3)
try:
    run(s)
    err = None
except wf.WeatherFetchError as exc:
    err = exc
check("H5 連線錯誤重試 2 次並分類", "calls=3、UpstreamConnectionError",
      {"calls": len(s.calls), "err": type(err).__name__, "msg": getattr(err, "user_message", None)},
      len(s.calls) == 3 and isinstance(err, wf.UpstreamConnectionError))

# 6. 逾時分類
s = FakeSession([requests.Timeout("slow")] * 3)
try:
    run(s)
    err = None
except wf.WeatherFetchError as exc:
    err = exc
check("H6 逾時分類", "UpstreamTimeoutError、文案含逾時",
      {"err": type(err).__name__, "msg": getattr(err, "user_message", None)},
      isinstance(err, wf.UpstreamTimeoutError) and "逾時" in err.user_message)

# 7. 壞 JSON 不重試
s = FakeSession([FakeResponse(json_error=ValueError("bad json"))])
try:
    run(s)
    err = None
except wf.WeatherFetchError as exc:
    err = exc
check("H7 壞 JSON → UpstreamPayloadError，不重試", "calls=1",
      {"calls": len(s.calls), "err": type(err).__name__},
      len(s.calls) == 1 and isinstance(err, wf.UpstreamPayloadError))

# 8. 缺 daily 欄位
s = FakeSession([FakeResponse(payload={"hourly": {}})])
try:
    run(s)
    err = None
except wf.WeatherFetchError as exc:
    err = exc
check("H8 缺 daily → UpstreamPayloadError", "不拋 KeyError/TypeError",
      {"err": type(err).__name__}, isinstance(err, wf.UpstreamPayloadError))

# 9. 空資料
s = FakeSession([FakeResponse(payload={"daily": {"time": [], "temperature_2m_max": [],
                                                "temperature_2m_min": []}})])
try:
    run(s)
    err = None
except wf.WeatherFetchError as exc:
    err = exc
check("H9 空資料 → UpstreamPayloadError", "不產生空 DataFrame 出圖",
      {"err": type(err).__name__}, isinstance(err, wf.UpstreamPayloadError))

# 10. 部分 null / 字串數字
payload = {"daily": {"time": ["2026-12-25", "2026-12-26", "2026-12-27"],
                     "temperature_2m_max": [20.6, None, "13.1"],
                     "temperature_2m_min": [12.6, 10.2, None]}}
s = FakeSession([FakeResponse(payload=payload)])
df = run(s)
check("H10 null/字串數字轉為 NaN 而非爆掉", "2 個 NaN、1 個字串轉 float",
      {"max": df["Max Temp"].tolist(), "min": df["Min Temp"].tolist()},
      df["Max Temp"].isna().sum() == 1 and df["Min Temp"].isna().sum() == 1
      and df["Max Temp"].iloc[2] == 13.1)

# 11. 長度不一致（陣列長短不同）以最短為準
payload = {"daily": {"time": ["a", "b", "c"], "temperature_2m_max": [1.0, 2.0],
                     "temperature_2m_min": [3.0, 4.0, 5.0]}}
s = FakeSession([FakeResponse(payload=payload)])
df = run(s)
check("H11 陣列長度不一致時截短", "3 筆長度 → 2 列",
      {"rows": len(df)}, len(df) == 2)

# 12. fetch_many 單市失敗不影響其他
class MixedSession:
    def __init__(self):
        self.n = 0

    def get(self, url, params=None, timeout=None):
        self.n += 1
        if self.n <= 3:  # 第一市的 3 次嘗試全部失敗
            raise requests.ConnectionError("down")
        return FakeResponse(payload=PAYLOAD)


targets = [{"key": "Taipei", "lat": 25.0, "lon": 121.0, "name_tw": "台北市"},
           {"key": "Kaohsiung", "lat": 22.6, "lon": 120.3, "name_tw": "高雄市"}]
frames, failures = wf.fetch_many(targets, 2, session=MixedSession(), sleep=lambda *_: None)
check("H12 單市失敗不拖垮其他", "1 成功 + 1 失敗原因",
      {"frames": [f.key for f in frames], "failures": failures},
      [f.key for f in frames] == ["Kaohsiung"] and list(failures) == ["Taipei"])

# 13. CSV 輸出
path = "/tmp/verify/out.csv"
wf.save_to_csv(pd.DataFrame({"Date": ["2026-12-25"], "Max Temp": [20.6], "Min Temp": [12.6]}),
               "Taipei", path)
content = open(path, "rb").read()
check("H13 CSV 輸出（utf-8-sig）", "檔案存在、含 BOM、含欄位",
      {"size": len(content), "bom": content[:3]},
      content.startswith(b"\xef\xbb\xbf") and "Max Temp".encode() in content)

# 14. 繪圖輸出（單市/多市、desktop/mobile）
import itertools  # noqa: E402
import os  # noqa: E402

df1 = pd.DataFrame({"Date": ["2026-12-25", "2026-12-26"], "Max Temp": [20.6, 12.6],
                    "Min Temp": [12.6, 10.2]})
series1 = [wf.CitySeries("Taipei", "台北市", df1)]
series2 = [wf.CitySeries("Taipei", "台北市", df1), wf.CitySeries("Kaohsiung", "高雄市", df1)]
for name, series, variant, mode in itertools.product(
        ("single", "multi"), (series1, series2), ("desktop", "mobile"), ("both", "max")):
    out = f"/tmp/verify/plot_{name}_{variant}_{mode}.png"
    wf.plot_temperature_trend(series, out, variant=variant, mode=mode)
    ok = os.path.exists(out) and os.path.getsize(out) > 5000
    check(f"H14 繪圖 {name}/{variant}/{mode}", "產生 PNG 且大小合理",
          {"size": os.path.getsize(out) if os.path.exists(out) else None}, ok)

# 15. 無任何資料時拋錯
try:
    wf.plot_temperature_trend([wf.CitySeries("Taipei", "台北市", pd.DataFrame())], "/tmp/verify/x.png")
    raised = False
except ValueError:
    raised = True
check("H15 空資料繪圖拋 ValueError（路由層會顯示而非 500）", "拋 ValueError", {"raised": raised}, raised)

fails = [r for r in RESULTS if not r[3]]
print("\nTOTAL", len(RESULTS), "FAIL", len(fails))
