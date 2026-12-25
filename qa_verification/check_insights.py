"""洞察純函式獨立驗收：用手算期望值比對 compute_insights / compute_comparison。

不啟動 Flask、不碰網路，資料全為人造。
"""
from __future__ import annotations

import sys
from dataclasses import dataclass

import pandas as pd

sys.path.insert(0, "/workspace/weather_dashboard-cyga5g77/app")
import insights  # noqa: E402

RESULTS = []


def check(item, expectation, observed, ok):
    RESULTS.append((item, expectation, observed, ok))
    print(("PASS " if ok else "FAIL ") + item + " | " + str(observed)[:320])


def df_of(dates, highs, lows):
    return pd.DataFrame({"Date": dates, "Max Temp": highs, "Min Temp": lows})


A = df_of(["2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29"],
          [20.6, 12.6, 13.1, 24.3, 18.0],
          [12.6, 10.2, 8.3, 21.0, 15.5])

out = insights.compute_insights(A)
expected = [
    ("hottest", "12/28 最熱，高溫 24.3°C"),
    ("coldest", "12/26 最冷，高溫 12.6°C"),
    ("diurnal", "12/25 日夜溫差最大 8.0°C（20.6 / 12.6）"),
    ("next_day", "12/26 較 12/25 降 8.0°C"),
]
got = [(i["key"], i["text"]) for i in out]
check("I1 五日資料：最熱/最冷/日夜溫差/隔日變化", expected, got, got == expected)

B = df_of(["2026-12-25"], [20.6], [12.6])
out = insights.compute_insights(B)
check("I2 單日退化：只給當日高低溫，不出現最熱/最冷重複",
      [("single_day", "12/25 高溫 20.6°C、低溫 12.6°C")],
      [(i["key"], i["text"]) for i in out],
      [(i["key"], i["text"]) for i in out] == [("single_day", "12/25 高溫 20.6°C、低溫 12.6°C")])

C = df_of(["2026-12-25", "2026-12-26", "2026-12-27"], [20.6, None, 13.1], [12.6, 10.2, None])
out = insights.compute_insights(C)
texts = [i["text"] for i in out]
check("I3 含 null：不得出現 nan 文案、不得拋錯、跳過無效隔日比較",
      ["12/25 最熱，高溫 20.6°C", "12/27 最冷，高溫 13.1°C",
       "12/25 日夜溫差最大 8.0°C（20.6 / 12.6）", "本週高溫差 7.5°C"],
      texts,
      texts == ["12/25 最熱，高溫 20.6°C", "12/27 最冷，高溫 13.1°C",
                "12/25 日夜溫差最大 8.0°C（20.6 / 12.6）", "本週高溫差 7.5°C"]
      and not any("nan" in t.lower() for t in texts))

D = df_of(["2026-12-25", "2026-12-26"], [None, None], [None, None])
check("I4 全 null → 回空 list", [], insights.compute_insights(D), insights.compute_insights(D) == [])
check("I5 空 DataFrame → 回空 list", [], insights.compute_insights(pd.DataFrame()),
      insights.compute_insights(pd.DataFrame()) == [])
check("I6 None 輸入 → 回空 list", [], insights.compute_insights(None), insights.compute_insights(None) == [])

E = df_of(["2026-12-25", "2026-12-26"], [20.0, 20.0], [10.0, 10.0])
out = insights.compute_insights(E)
check("I7 高溫持平：不得寫成「最熱=最冷」兩個矛盾句",
      "第一個項目為 flat 且無 hottest/coldest 重複",
      [(i["key"], i["text"]) for i in out],
      out[0]["key"] == "flat" and all(i["key"] != "coldest" for i in out)
      and sum(1 for i in out if i["key"] in ("hottest", "coldest")) == 0)

out = insights.compute_insights(A, max_items=2)
check("I8 max_items 上限生效", "只回 2 條", len(out), len(out) == 2)

F = df_of(["2026-12-27", "2026-12-25", "2026-12-26"], [15.0, 20.0, 18.0], [5.0, 10.0, 8.0])
out = insights.compute_insights(F)
next_day = [i for i in out if i["key"] == "next_day"]
check("I9 日期未排序時（API 契約為已排序，僅作韌性觀察）",
      "不拋錯；隔日變化以列順序計算",
      {"order": [(i["key"], i["text"]) for i in out], "next_day": next_day},
      isinstance(out, list) and len(out) >= 1)

# ---- 跨市比較 -------------------------------------------------------------
@dataclass
class S:
    name_tw: str
    df: pd.DataFrame


a = S("台北市", df_of(["2026-12-25", "2026-12-26", "2026-12-27"], [20.0, 25.0, 18.0], [10, 12, 9]))
b = S("高雄市", df_of(["2026-12-25", "2026-12-26", "2026-12-27"], [22.0, 20.0, 19.0], [14, 13, 12]))
comp = insights.compute_comparison([a, b])
check("I10 跨市最大單日高溫差（手算 5.0°C，12/26）",
      {"value": 5.0, "date": "12/26", "warm": "台北市", "cool": "高雄市"},
      comp,
      comp and comp["value"] == 5.0 and comp["date"] == "12/26"
      and comp["warm"]["name"] == "台北市" and comp["cool"]["name"] == "高雄市"
      and "5.0°C" in comp["text"])

c = S("台中市", df_of(["2026-12-25", "2026-12-26"], [None, 30.0], [None, 20.0]))
comp2 = insights.compute_comparison([a, b, c])
check("I11 第三市缺值時仍以有值日比較", "12/26 台中 30.0 最高 → 溫差 10.0°C（台中/高雄）",
      comp2, comp2 and comp2["value"] == 10.0 and comp2["date"] == "12/26"
      and comp2["warm"]["name"] == "台中市")

check("I12 單市不產生比較", None, insights.compute_comparison([a]),
      insights.compute_comparison([a]) is None)
check("I13 空序列不拋錯", None, insights.compute_comparison([]), insights.compute_comparison([]) is None)

empty = S("空市", pd.DataFrame())
check("I14 空 DataFrame 的市被忽略", {"value": 5.0}, "",
      insights.compute_comparison([a, b, empty])["value"] == 5.0)

# ---- 與圖表 x 軸格式一致性 -------------------------------------------------
check("I15 format_day 與圖表同格式 M/D", ["12/25", "01/01", ""],
      [insights.format_day("2026-12-25"), insights.format_day(pd.Timestamp("2027-01-01")), insights.format_day(None)],
      [insights.format_day("2026-12-25"), insights.format_day(pd.Timestamp("2027-01-01")),
       insights.format_day(None)] == ["12/25", "01/01", ""])

fails = [r for r in RESULTS if not r[3]]
print("\nTOTAL", len(RESULTS), "FAIL", len(fails))
for item, exp, obs, ok in fails:
    print("  FAILED:", item, "|", exp, "|", obs)
