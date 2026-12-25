"""字型與 °C 渲染驗收：字型解析、字元覆蓋、繪圖缺字警告、輸出 PNG 證據。"""
from __future__ import annotations

import logging
import os
import shutil
import sys

import matplotlib
from matplotlib import font_manager
from matplotlib.ft2font import FT2Font

sys.path.insert(0, "/workspace/weather_dashboard-cyga5g77/app")
import pandas as pd  # noqa: E402
import weather_fetcher as wf  # noqa: E402

RESULTS = []


def check(item, expectation, observed, ok):
    RESULTS.append((item, expectation, observed, ok))
    print(("PASS " if ok else "FAIL ") + item + " | " + str(observed)[:300])


print("ACTIVE_FONT =", wf.ACTIVE_FONT)
check("J1 實際選用字型", "非 sans-serif 的 CJK 字型", {"family": wf.ACTIVE_FONT,
      "rcParams": matplotlib.rcParams["font.sans-serif"][:3]},
      wf.ACTIVE_FONT != "sans-serif" and ("CJK" in wf.ACTIVE_FONT or "Noto" in wf.ACTIVE_FONT))

path = font_manager.findfont(font_manager.FontProperties(family=wf.ACTIVE_FONT))
print("font file:", path)
check("J2 字型檔存在於檔案系統", path.endswith((".ttf", ".ttc", ".otf")), path, os.path.exists(path))

ft = FT2Font(path)
sample = ("台北市 新北市 桃園市 台中市 台南市 高雄市 基隆市 新竹市 嘉義市 花蓮縣 台東縣 宜蘭縣"
          "日氣溫預報趨勢 日氣溫對比 日期 氣溫（°C） 最高溫 最低溫 0123456789.-/")
missing = []
for ch in sorted(set(sample)):
    if ch.isspace():
        continue
    if ft.get_char_index(ord(ch)) == 0:
        missing.append(ch)
check("J3 圖表用到的所有中文字與 °C/數字都有字形", "missing = []", {"missing": missing}, not missing)

# 繪圖並攔截「Glyph missing from current font」警告
log_stream = []
handler = logging.Handler()
handler.emit = lambda record: log_stream.append(record.getMessage())
logging.getLogger("matplotlib").addHandler(handler)
logging.getLogger("matplotlib.font_manager").addHandler(handler)

os.makedirs("/tmp/verify/font", exist_ok=True)
df = pd.DataFrame({
    "Date": ["2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29"],
    "Max Temp": [20.6, 12.6, 13.1, 24.3, 18.0],
    "Min Temp": [12.6, 10.2, 8.3, 21.0, 15.5],
})
multi = [wf.CitySeries("Taipei", "台北市", df),
         wf.CitySeries("Kaohsiung", "高雄市", df.assign(**{"Max Temp": [28.1, 20.0, 19.5, 26.0, 22.2],
                                                            "Min Temp": [18.0, 15.2, 14.4, 20.1, 17.5]}))]
outputs = {}
for name, series, variant, mode in (
    ("single_desktop", [wf.CitySeries("Taipei", "台北市", df)], "desktop", "both"),
    ("single_mobile", [wf.CitySeries("Taipei", "台北市", df)], "mobile", "both"),
    ("multi3_desktop", multi + [wf.CitySeries("Taichung", "台中市", df)], "desktop", "max"),
    ("multi3_mobile", multi + [wf.CitySeries("Taichung", "台中市", df)], "mobile", "both"),
):
    out = f"/tmp/verify/font/{name}.png"
    wf.plot_temperature_trend(series, out, variant=variant, mode=mode)
    outputs[name] = out
    print(f"{name}: {os.path.getsize(out)} bytes, {matplotlib.image.imread(out).shape}")

bad = [msg for msg in log_stream if "missing from" in msg.lower() or "glyph" in msg.lower()]
check("J4 繪圖過程無缺字警告（Glyph missing / findfont fallback）", "無缺字訊息", bad, not bad)

for name, src in outputs.items():
    dst = f"/workspace/weather_dashboard-cyga5g77/evidence/chart_{name}.png"
    shutil.copy(src, dst)
print("證據圖:", ", ".join(outputs))
fails = [r for r in RESULTS if not r[3]]
print("\nTOTAL", len(RESULTS), "FAIL", len(fails))
