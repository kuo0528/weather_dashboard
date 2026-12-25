"""標註幾何驗收：標註是否落在繪圖區內、彼此不重疊、不被折線穿過。

做法：暫時停用 plt.close，取得 figure 後量測文字與線段的顯示座標。
"""
from __future__ import annotations

import itertools
import sys

import pandas as pd

sys.path.insert(0, "/workspace/weather_dashboard-cyga5g77/app")
import matplotlib.pyplot as plt  # noqa: E402
import weather_fetcher as wf  # noqa: E402

RESULTS = []


def check(item, expectation, observed, ok):
    RESULTS.append((item, expectation, observed, ok))
    print(("PASS " if ok else "FAIL ") + item + " | " + str(observed)[:400])


def df_of(highs, lows, start=25):
    n = len(highs)
    return pd.DataFrame({"Date": [f"2026-12-{start+i:02d}" for i in range(n)],
                         "Max Temp": highs, "Min Temp": lows})


TAIPEI = df_of([20.6, 12.6, 13.1, 24.3, 18.0], [12.6, 10.2, 8.3, 21.0, 15.5])
KAO = df_of([28.1, 20.0, 19.5, 26.0, 22.2], [18.0, 15.2, 14.4, 20.1, 17.5])
TCH = df_of([24.0, 18.0, 17.5, 24.3, 20.0], [16.0, 13.0, 12.8, 18.5, 15.0])

CASES = [
    ("單市 desktop/both", [wf.CitySeries("Taipei", "台北市", TAIPEI)], "desktop", "both"),
    ("單市 mobile/both", [wf.CitySeries("Taipei", "台北市", TAIPEI)], "mobile", "both"),
    ("3 市 desktop/max", [wf.CitySeries("Taipei", "台北市", TAIPEI),
                          wf.CitySeries("Kaohsiung", "高雄市", KAO),
                          wf.CitySeries("Taichung", "台中市", TCH)], "desktop", "max"),
    ("3 市 mobile/both", [wf.CitySeries("Taipei", "台北市", TAIPEI),
                          wf.CitySeries("Kaohsiung", "高雄市", KAO),
                          wf.CitySeries("Taichung", "台中市", TCH)], "mobile", "both"),
    ("2 市 mobile/max", [wf.CitySeries("Taipei", "台北市", TAIPEI),
                         wf.CitySeries("Kaohsiung", "高雄市", KAO)], "mobile", "max"),
]

orig_close = plt.close
plt.close = lambda *args, **kwargs: None  # 保留 figure 供量測
try:
    for name, series, variant, mode in CASES:
        plt.close("all")
        out = f"/tmp/verify/annot_{variant}_{mode}_{len(series)}.png"
        wf.plot_temperature_trend(series, out, variant=variant, mode=mode)
        fig = plt.gcf()
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        ax = fig.axes[0]
        ax_box = ax.get_window_extent(renderer)
        # 資料點與線段（顯示座標）
        line_points = []
        for line in ax.lines:
            xs, ys = line.get_xdata(), line.get_ydata()
            pts = [ax.transData.transform((x, y)) for x, y in zip(xs, ys)]
            for p, q in zip(pts, pts[1:]):
                for step in range(21):
                    t = step / 20
                    line_points.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
            line_points.extend(pts)

        texts = [t for t in ax.texts if t.get_text().endswith("°C")]
        boxes = [(t.get_text(), t.get_window_extent(renderer)) for t in texts]

        outside = [(txt, round(b.x0, 1), round(ax_box.x0, 1), round(b.x1, 1), round(ax_box.x1, 1),
                    round(b.y0, 1), round(ax_box.y0, 1), round(b.y1, 1), round(ax_box.y1, 1))
                   for txt, b in boxes
                   if b.x0 < ax_box.x0 - 1 or b.x1 > ax_box.x1 + 1
                   or b.y0 < ax_box.y0 - 1 or b.y1 > ax_box.y1 + 1]
        overlaps = []
        for (t1, b1), (t2, b2) in itertools.combinations(boxes, 2):
            if b1.overlaps(b2):
                ix = min(b1.x1, b2.x1) - max(b1.x0, b2.x0)
                iy = min(b1.y1, b2.y1) - max(b1.y0, b2.y0)
                if ix > 1 and iy > 1:
                    overlaps.append((t1, t2, round(ix, 1), round(iy, 1)))
        crossings = 0
        crossed_texts = set()
        for x, y in line_points:
            for txt, b in boxes:
                if b.x0 + 1 <= x <= b.x1 - 1 and b.y0 + 1 <= y <= b.y1 - 1:
                    crossings += 1
                    crossed_texts.add(txt)
                    break

        # 交叉處若標註有半透明白底遮蓋，文字仍可讀；沒有白底就算真缺陷
        masked = all(
            (t.get_bbox_patch() is not None
             and (t.get_bbox_patch().get_alpha() or 0) >= 0.6)
            for t in texts if t.get_text() in crossed_texts
        ) if crossed_texts else True

        check(f"L1 {name}：標註全在繪圖區內", "0 個越界", {"texts": len(boxes), "outside": outside},
              boxes and not outside)
        check(f"L2 {name}：標註彼此不重疊", "0 組重疊", {"overlaps": overlaps}, not overlaps)
        check(f"L3 {name}：折線穿越標註時已被白底遮蓋", "交叉處皆有白底（可讀）",
              {"sample_points": len(line_points), "inside": crossings,
               "crossed_labels": sorted(crossed_texts), "masked": masked}, masked)

        legend = ax.get_legend()
        if legend is not None:
            lb = legend.get_window_extent(renderer)
            hits = [(txt, b) for txt, b in boxes if lb.overlaps(b)]
            inside = (lb.x0 >= ax_box.x0 - 1 and lb.x1 <= ax_box.x1 + 1
                      and lb.y0 >= ax_box.y0 - 1 and lb.y1 <= ax_box.y1 + 1)
            check(f"L4 {name}：圖內圖例不擋住標註且完整在軸內", "與標註 0 交集、在 axes 內",
                  {"legend": [round(float(v), 1) for v in (lb.x0, lb.y0, lb.x1, lb.y1)],
                   "annotation_hits": [h[0] for h in hits], "inside_axes": bool(inside)},
                  not hits and inside)
        else:
            fig_legend = fig.legends[0] if fig.legends else None
            lb = fig_legend.get_window_extent(renderer) if fig_legend else None
            check(f"L4 {name}：圖外圖例位於繪圖區下方", "圖例頂端 ≤ axes 底部",
                  {"legend_below": bool(lb) and lb.y1 <= ax_box.y0 + 1,
                   "legend_y1": round(float(lb.y1), 1) if lb else None,
                   "axes_y0": round(float(ax_box.y0), 1)},
                  bool(lb) and lb.y1 <= ax_box.y0 + 1)
finally:
    plt.close = orig_close
    plt.close("all")

fails = [r for r in RESULTS if not r[3]]
print("\nTOTAL", len(RESULTS), "FAIL", len(fails))
for item, exp, obs, ok in fails:
    print("  FAILED:", item, "|", obs)
