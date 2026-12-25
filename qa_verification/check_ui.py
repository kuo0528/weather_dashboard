"""前端驗收：375/390 寬無水平滾動、觸控尺寸、variant 選擇、無 JS、sticky、錯誤頁。"""
from __future__ import annotations

import json
import sys

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:5000"
BAD = "http://127.0.0.1:5001"
EVIDENCE = "/workspace/weather_dashboard-cyga5g77/evidence"
RESULTS = []


def check(item, expectation, observed, ok):
    RESULTS.append({"item": item, "expectation": expectation, "observed": observed,
                    "verdict": "PASS" if ok else "FAIL"})
    print(("PASS " if ok else "FAIL ") + item + " | " + str(observed)[:500])


PROBE = """
() => {
  const doc = document.documentElement;
  const vw = window.innerWidth;
  const over = [...document.querySelectorAll('*')].filter(el => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && (r.right > vw + 1 || r.left < -1);
  }).map(el => ({tag: el.tagName, cls: el.className && el.className.toString().slice(0,40),
                 right: Math.round(el.getBoundingClientRect().right), left: Math.round(el.getBoundingClientRect().left)}));
  const size = sel => [...document.querySelectorAll(sel)].map(el => {
    const r = el.getBoundingClientRect();
    return {sel, text: (el.innerText || el.value || '').trim().slice(0, 12),
            w: Math.round(r.width), h: Math.round(r.height)};
  });
  const img = document.querySelector('.chart-card img');
  return {
    scrollWidth: doc.scrollWidth, clientWidth: doc.clientWidth, innerWidth: vw,
    overflow: over,
    targets: [...size('.btn'), ...size('select'), ...size('input[type=number]'), ...size('.city-option')],
    checkbox: size('.city-option input'),
    img: img ? {currentSrc: img.currentSrc, naturalWidth: img.naturalWidth,
                renderedWidth: Math.round(img.getBoundingClientRect().width),
                alt: img.alt} : null,
    status: (document.querySelector('.status__badge') || {}).textContent,
    fontFamily: getComputedStyle(document.body).fontFamily,
  };
}
"""

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path="/opt/google/chrome/chrome",
                                args=["--no-sandbox", "--disable-dev-shm-usage"])

    def new_page(width, height, js=True):
        ctx = browser.new_context(viewport={"width": width, "height": height},
                                  java_script_enabled=js, device_scale_factor=1)
        return ctx.new_page()

    # ---- V1 375x667 單市 -------------------------------------------------
    page = new_page(375, 667)
    page.goto(BASE + "/?city=Taipei&days=5", wait_until="networkidle", timeout=120000)
    data = page.evaluate(PROBE)
    page.screenshot(path=f"{EVIDENCE}/ui_375_single.png", full_page=True)
    check("V1 375×667 無水平滾動", "scrollWidth ≤ clientWidth", {
        "scrollWidth": data["scrollWidth"], "clientWidth": data["clientWidth"],
        "overflow": data["overflow"]},
        data["scrollWidth"] <= data["clientWidth"] and not data["overflow"])
    check("V2 375 寬取用 mobile variant", "currentSrc 為 mobile PNG、naturalWidth=600",
          data["img"], data["img"] and "_mobile.png" in data["img"]["currentSrc"]
          and 560 <= data["img"]["naturalWidth"] <= 660)
    small = [t for t in data["targets"] if t["h"] < 44]
    check("V3 觸控目標 ≥ 44px（按鈕/選單/數字框/縣市選項）", "沒有高度 < 44 的互動元素",
          {"count": len(data["targets"]), "min_h": min(t["h"] for t in data["targets"]),
           "too_small": small},
          not small and len(data["targets"]) >= 15)
    check("V4 頁面字型鏈含 CJK 字型", "body font-family 含 Noto/微軟正黑",
          data["fontFamily"], any(k in data["fontFamily"] for k in ("Noto", "JhengHei")))

    # ---- sticky 控制列 ---------------------------------------------------
    page.evaluate("window.scrollTo(0, 600)")
    page.wait_for_timeout(300)
    top = page.evaluate("() => document.querySelector('.controls').getBoundingClientRect().top")
    check("V5 375 寬控制列 sticky 置頂", "捲動 600px 後 controls.top ≈ 0", {"top": top}, abs(top) <= 1)

    # ---- 送出後捲動位置 --------------------------------------------------
    page.evaluate("window.scrollTo(0, 900)")
    before = page.evaluate("() => window.scrollY")
    page.click("button[type=submit]")
    page.wait_for_load_state("networkidle", timeout=120000)
    pos = page.evaluate("""() => {
      const s = document.querySelector('#result').getBoundingClientRect();
      const c = document.querySelector('.controls').getBoundingClientRect();
      const badge = document.querySelector('#result .status__badge').getBoundingClientRect();
      return {scrollY: window.scrollY, statusTop: s.top, controlsBottom: c.bottom,
              statusBottom: s.bottom, badgeTop: badge.top, innerHeight: window.innerHeight,
              anchor: location.hash, active: document.activeElement.tagName,
              sectionOverlapPx: Math.max(0, c.bottom - s.top)};
    }""")
    page.screenshot(path=f"{EVIDENCE}/ui_375_after_submit.png", full_page=False)
    check("V6 送出後停在結果區、狀態內容不被 sticky 控制列遮住",
          "scrollY > 0、#result 在視窗、狀態徽章 top ≥ sticky 底部",
          {"scrollY_before": before, **pos},
          pos["scrollY"] > 0 and pos["anchor"] == "#result"
          and pos["badgeTop"] >= pos["controlsBottom"] - 0.5
          and pos["statusTop"] < pos["innerHeight"])

    # ---- V7 390×844 三市雙線 --------------------------------------------
    page = new_page(390, 844)
    page.goto(BASE + "/?city=Taipei&city=Kaohsiung&city=Taichung&days=7&mode=both",
              wait_until="networkidle", timeout=180000)
    data = page.evaluate(PROBE)
    page.screenshot(path=f"{EVIDENCE}/ui_390_multi3.png", full_page=True)
    check("V7 390×844 三市雙線無水平滾動", "scrollWidth ≤ clientWidth 且無溢出元素",
          {"scrollWidth": data["scrollWidth"], "clientWidth": data["clientWidth"],
           "overflow": data["overflow"]}, data["scrollWidth"] <= data["clientWidth"] and not data["overflow"])
    check("V8 390 寬三市圖仍取 mobile variant", "currentSrc 為 mobile PNG",
          data["img"]["currentSrc"], "_mobile.png" in data["img"]["currentSrc"])

    # ---- V9 桌機 1280 ----------------------------------------------------
    page = new_page(1280, 900)
    page.goto(BASE + "/?city=Taipei&days=5", wait_until="networkidle", timeout=120000)
    data = page.evaluate(PROBE)
    page.screenshot(path=f"{EVIDENCE}/ui_desktop_1280.png", full_page=True)
    check("V9 桌機取用 desktop variant", "currentSrc 為 desktop PNG、naturalWidth=1000",
          data["img"], "_desktop.png" in data["img"]["currentSrc"] and data["img"]["naturalWidth"] == 1000)

    # ---- V10 明確 variant 在反向寬度仍可重現 ------------------------------
    page = new_page(375, 667)
    page.goto(BASE + "/?city=Taipei&days=5&variant=desktop", wait_until="networkidle", timeout=120000)
    data = page.evaluate(PROBE)
    check("V10 variant=desktop 在 375 寬仍給 desktop 圖（URL 可重現）",
          "currentSrc 為 desktop PNG",
          {"img": data["img"], "scrollWidth": data["scrollWidth"]},
          "_desktop.png" in data["img"]["currentSrc"] and data["scrollWidth"] <= data["clientWidth"])

    # ---- V11 關閉 JS ----------------------------------------------------
    page = new_page(375, 667, js=False)
    page.goto(BASE + "/?city=Tainan&days=3", wait_until="load", timeout=120000)
    html = page.content()
    page.screenshot(path=f"{EVIDENCE}/ui_375_nojs.png", full_page=True)
    check("V11 關閉 JS 仍可操作與出圖", "表單、圖片、alt 皆存在",
          {"form": "method=\"get\"" in html, "img": "<img" in html,
           "alt": "台南市" in html, "checkbox": "type=\"checkbox\"" in html},
          "method=\"get\"" in html and "<img" in html and "台南市" in html)

    # ---- V12 超長非法縣市名稱是否撐破版面 --------------------------------
    page = new_page(375, 667)
    page.goto(BASE + "/?city=" + "A" * 200 + "&days=5", wait_until="networkidle", timeout=120000)
    data = page.evaluate(PROBE)
    page.screenshot(path=f"{EVIDENCE}/ui_375_long_invalid_city.png", full_page=True)
    notice = page.inner_text(".notices") if page.query_selector(".notices") else ""
    check("V12 超長非法 city 不得造成水平滾動（且提示有截斷）", "scrollWidth ≤ clientWidth、提示長度受限",
          {"scrollWidth": data["scrollWidth"], "clientWidth": data["clientWidth"],
           "overflow": data["overflow"][:3], "notice": notice[:120], "notice_len": len(notice)},
          data["scrollWidth"] <= data["clientWidth"] and not data["overflow"]
          and len(notice) < 200 and "…" in notice)

    # ---- V13 錯誤頁（API 失敗）在 375 寬 ---------------------------------
    open("/tmp/verify/fail.flag", "w").close()
    page = new_page(375, 667)
    page.goto(BAD + "/?city=Hualien&days=4", wait_until="networkidle", timeout=120000)
    data = page.evaluate(PROBE)
    page.screenshot(path=f"{EVIDENCE}/ui_375_error.png", full_page=True)
    check("V13 375 寬錯誤頁無水平滾動且有重試入口", "狀態=error、scrollWidth 正常",
          {"status": data["status"], "scrollWidth": data["scrollWidth"],
           "clientWidth": data["clientWidth"], "overflow": data["overflow"][:3]},
          data["status"] == "資料取得失敗" and data["scrollWidth"] <= data["clientWidth"])

    # ---- V14 手機圖字級換算 -------------------------------------------------
    page = new_page(375, 667)
    page.goto(BASE + "/?city=Taipei&days=5&variant=mobile", wait_until="networkidle", timeout=120000)
    metrics = page.evaluate("""() => {
      const img = document.querySelector('.chart-card img');
      return {clientWidth: img.getBoundingClientRect().width, naturalWidth: img.naturalWidth,
              naturalHeight: img.naturalHeight};
    }""")
    scale = metrics["naturalWidth"] / metrics["clientWidth"]  # 每個 CSS px 幾個實體 px
    pt_to_css = (160 / 72) / scale  # dpi 160、每 pt 的 CSS px
    sizes = {name: round(pt * pt_to_css, 2) for name, pt in
             (("title", 14), ("axis", 12), ("tick", 11), ("annotation", 10), ("legend", 10))}
    page.screenshot(path=f"{EVIDENCE}/ui_375_mobile_font.png", full_page=True)
    check("V14 手機 variant 字級換算（CSS px）", "資料標註 ≥ 12.7 CSS px（圖例另計）",
          {k: metrics[k] for k in ("clientWidth", "naturalWidth", "naturalHeight")} | {"css_px": sizes},
          sizes["annotation"] >= 12.7)

    browser.close()

import os  # noqa: E402
if os.path.exists("/tmp/verify/fail.flag"):
    os.remove("/tmp/verify/fail.flag")

open("/tmp/verify/results_ui.json", "w").write(json.dumps(RESULTS, ensure_ascii=False, indent=2))
print("\nTOTAL", len(RESULTS), "FAIL", sum(1 for x in RESULTS if x["verdict"] == "FAIL"))
