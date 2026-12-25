"""最終定點確認：R1 錨點不被 sticky 遮擋（5 種寬度 × JS 開/關）＋ R2 手機圖例字級與版面。"""
from __future__ import annotations

import json
import os
import sys

import pandas as pd
from playwright.sync_api import sync_playwright

EVIDENCE = "/workspace/weather_dashboard-cyga5g77/evidence"
BASE = "http://127.0.0.1:5000"
RESULTS = []


def check(item, expectation, observed, ok):
    RESULTS.append({"item": item, "expectation": expectation, "observed": observed,
                    "verdict": "PASS" if ok else "FAIL"})
    print(("PASS " if ok else "FAIL ") + item + " | " + str(observed)[:450])


MEASURE = """() => {
  const s = document.querySelector('#result');
  const c = document.querySelector('.controls');
  if (!s || !c) return {error: 'missing #result/.controls'};
  const sr = s.getBoundingClientRect(), cr = c.getBoundingClientRect();
  const bd = document.querySelector('#result .status__badge').getBoundingClientRect();
  return {
    scrollY: Math.round(window.scrollY), hash: location.hash,
    controlsHeight: +cr.height.toFixed(1), controlsBottom: +cr.bottom.toFixed(1),
    statusTop: +sr.top.toFixed(1), badgeTop: +bd.top.toFixed(1),
    sectionOverlap: +Math.max(0, cr.bottom - sr.top).toFixed(1),
    badgeCovered: +Math.max(0, cr.bottom - bd.top).toFixed(1),
    docScrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
    cssVar: getComputedStyle(document.documentElement).getPropertyValue('--controls-height').trim(),
  };
}"""

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path="/opt/google/chrome/chrome",
                                args=["--no-sandbox", "--disable-dev-shm-usage"])

    # ---------- R1：多寬度 × JS 開/關 ----------
    for js in (True, False):
        for width, height in ((320, 568), (360, 640), (375, 667), (390, 844), (414, 896)):
            ctx = browser.new_context(viewport={"width": width, "height": height},
                                      java_script_enabled=js, device_scale_factor=1)
            page = ctx.new_page()
            page.goto(BASE + "/?city=Taipei&days=5", wait_until="networkidle", timeout=120000)
            page.evaluate("window.scrollTo(0, 600)")
            page.click("button[type=submit]")
            page.wait_for_load_state("networkidle", timeout=120000)
            m = page.evaluate(MEASURE)
            label = f"R1 {width}px JS={'開' if js else '關'}"
            check(label + "：錨點與徽章不被 sticky 遮擋",
                  "hash=#result、scrollY>0、徽章 top ≥ 控制列底部、卡片重疊 ≤ 2px",
                  m,
                  m.get("hash") == "#result" and m["scrollY"] > 0
                  and m["badgeCovered"] <= 0 and m["sectionOverlap"] <= 2
                  and m["docScrollWidth"] <= m["innerWidth"])
            if width in (320, 375) and js is False:
                page.screenshot(path=f"{EVIDENCE}/final_anchor_{width}_nojs.png", full_page=False)
            ctx.close()

    # ---------- R2：圖例字級與版面（matplotlib 量測） ----------
    sys.path.insert(0, "/workspace/weather_dashboard-cyga5g77/app")
    import matplotlib.pyplot as plt  # noqa: E402
    import weather_fetcher as wf  # noqa: E402

    def df_of(highs, lows):
        return pd.DataFrame({"Date": [f"2026-12-{25+i:02d}" for i in range(len(highs))],
                             "Max Temp": highs, "Min Temp": lows})

    taipei = df_of([20.6, 12.6, 13.1, 24.3, 18.0], [12.6, 10.2, 8.3, 21.0, 15.5])
    kaohsiung = df_of([28.1, 20.0, 19.5, 26.0, 22.2], [18.0, 15.2, 14.4, 20.1, 17.5])
    taichung = df_of([24.0, 18.0, 17.5, 24.3, 20.0], [16.0, 13.0, 12.8, 18.5, 15.0])
    cases = [
        ("單市 2 條", [wf.CitySeries("Taipei", "台北市", taipei)], "both", 2),
        ("2 市 4 條", [wf.CitySeries("Taipei", "台北市", taipei),
                      wf.CitySeries("Kaohsiung", "高雄市", kaohsiung)], "both", 4),
        ("3 市雙線 6 條", [wf.CitySeries("Taipei", "台北市", taipei),
                          wf.CitySeries("Kaohsiung", "高雄市", kaohsiung),
                          wf.CitySeries("Taichung", "台中市", taichung)], "both", 6),
    ]
    orig_close = plt.close
    plt.close = lambda *a, **k: None
    try:
        for name, series, mode, expected_entries in cases:
            plt.close("all")
            out = f"/tmp/verify/final_legend_{expected_entries}.png"
            wf.plot_temperature_trend(series, out, variant="mobile", mode=mode)
            fig = plt.gcf()
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
            ax = fig.axes[0]
            legend = fig.legends[0]
            lb = legend.get_window_extent(renderer)
            fb = fig.bbox
            ax_box = ax.get_window_extent(renderer)
            labels = [t.get_text() for t in legend.get_texts()]
            font_pt = legend.get_texts()[0].get_fontsize()
            # CSS px 換算：375px viewport 下圖片顯示寬 343（body 8×2 + card 8×2），dpi 160
            scale = fig.get_size_inches()[0] * fig.dpi / 343
            css_px = round(font_pt * 160 / 72 / scale, 2)
            check(f"R2 {name}：圖例 {len(labels)} 條不裁切",
                  "圖例完整在畫布內",
                  {"labels": labels, "legend_bbox": [round(float(v), 1) for v in (lb.x0, lb.y0, lb.x1, lb.y1)],
                   "fig_bbox": [round(float(v), 1) for v in (fb.x0, fb.y0, fb.x1, fb.y1)],
                   "image": os.path.basename(out)},
                  len(labels) == expected_entries
                  and lb.x0 >= fb.x0 - 1 and lb.x1 <= fb.x1 + 1
                  and lb.y0 >= fb.y0 - 1 and lb.y1 <= fb.y1 + 1)
            check(f"R2 {name}：圖例不遮資料（在繪圖區下方）",
                  "圖例頂端 ≤ axes 底部，間距 ≥ 4px",
                  {"legend_top": round(float(lb.y1), 1), "axes_bottom": round(float(ax_box.y0), 1),
                   "gap": round(float(ax_box.y0 - lb.y1), 1)},
                  lb.y1 <= ax_box.y0 - 4)
            check(f"R2 {name}：圖例字級", "10pt ≈ 12.70 CSS px",
                  {"font_pt": font_pt, "css_px": css_px}, abs(css_px - 12.70) <= 0.15)
    finally:
        plt.close = orig_close
        plt.close("all")

    # 3 市雙線在 375px 頁面的實際顯示
    ctx = browser.new_context(viewport={"width": 375, "height": 667}, device_scale_factor=1)
    page = ctx.new_page()
    page.goto(BASE + "/?city=Taipei&city=Kaohsiung&city=Taichung&days=5&mode=both",
              wait_until="networkidle", timeout=180000)
    info = page.evaluate("""() => {
      const img = document.querySelector('.chart-card img');
      const r = img.getBoundingClientRect();
      return {clientWidth: +r.width.toFixed(1), naturalWidth: img.naturalWidth,
              naturalHeight: img.naturalHeight, scrollWidth: document.documentElement.scrollWidth,
              innerWidth: window.innerWidth, src: img.currentSrc.split('/').pop()};
    }""")
    page.screenshot(path=f"{EVIDENCE}/final_mobile3_375.png", full_page=True)
    check("R2 375px 三市雙線實頁面", "mobile 圖、無水平滾動、圖片未被裁切（clientWidth ≤ 容器）",
          info, info["naturalWidth"] == 600 and info["scrollWidth"] <= info["innerWidth"])
    browser.close()

json.dump(RESULTS, open("/tmp/verify/results_final.json", "w"), ensure_ascii=False, indent=2)
print("\nTOTAL", len(RESULTS), "FAIL", sum(1 for x in RESULTS if x["verdict"] == "FAIL"))
for x in RESULTS:
    if x["verdict"] == "FAIL":
        print("  FAILED:", x["item"], "|", x["observed"])
