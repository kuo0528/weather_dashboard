"""Flask 入口：查詢即出圖的台灣氣溫預報看板。

路由只有一個 GET /：
1. 參數白名單化（city 多選、days 1–7、mode、variant、refresh）
2. 15 分鐘 TTL 的資料快取 + 渲染快取（PNG 落地，命中不重繪）
3. 失敗時誠實降級：有舊資料就顯示舊圖並標「非最新」，沒有就顯示錯誤與重試入口
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Flask, render_template, request, url_for

import insights
import weather_fetcher

app = Flask(__name__)

# Taiwan City Coordinates Mapping
CITIES = {
    "Taipei": {"lat": 25.0330, "lon": 121.5654, "name_tw": "台北市"},
    "NewTaipei": {"lat": 25.0123, "lon": 121.4657, "name_tw": "新北市"},
    "Taoyuan": {"lat": 24.9936, "lon": 121.3010, "name_tw": "桃園市"},
    "Taichung": {"lat": 24.1477, "lon": 120.6736, "name_tw": "台中市"},
    "Tainan": {"lat": 22.9997, "lon": 120.2270, "name_tw": "台南市"},
    "Kaohsiung": {"lat": 22.6273, "lon": 120.3014, "name_tw": "高雄市"},
    "Keelung": {"lat": 25.1276, "lon": 121.7392, "name_tw": "基隆市"},
    "Hsinchu": {"lat": 24.8138, "lon": 120.9675, "name_tw": "新竹市"},
    "Chiayi": {"lat": 23.4791, "lon": 120.4497, "name_tw": "嘉義市"},
    "Hualien": {"lat": 23.9769, "lon": 121.6044, "name_tw": "花蓮縣"},
    "Taitung": {"lat": 22.7583, "lon": 121.1444, "name_tw": "台東縣"},
    "Yilan": {"lat": 24.7570, "lon": 121.7530, "name_tw": "宜蘭縣"},
}

DEFAULT_CITY = "Taipei"
DEFAULT_DAYS = 5
DAYS_MIN, DAYS_MAX = 1, 7
MAX_CITIES = 3
MODES = ("max", "both")
VARIANTS = ("desktop", "mobile")
AUTO_VARIANT = "auto"

# 15 分鐘 TTL：Open-Meteo 為數值模型預報，短時間內重複查詢不會有新資料；
# 太長會讓「預報」失去意義，太短等於沒有快取。可用環境變數調整。
CACHE_TTL_SECONDS = int(os.environ.get("WEATHER_CACHE_TTL_SECONDS", "900"))
MAX_CACHED_IMAGES = int(os.environ.get("WEATHER_MAX_CACHED_IMAGES", "64"))
# 失敗冷卻：斷網時避免每個請求都重試 3 次打爆上游與拖慢回應
RETRY_COOLDOWN_SECONDS = int(os.environ.get("WEATHER_RETRY_COOLDOWN_SECONDS", "30"))

TIMEZONE_NAME = "Asia/Taipei"
TIMEZONE = ZoneInfo(TIMEZONE_NAME)
STATIC_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
IMAGE_PATTERN = re.compile(r"^forecast_[A-Za-z0-9_-]+\.png$")

app.logger.setLevel(logging.INFO)


# --------------------------------------------------------------------------- #
# 參數解析（集中一處，route 與 perform_update 都不再各自解析）
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Query:
    cities: tuple[str, ...]
    days: int
    mode: str
    variant: str
    refresh: bool
    notices: tuple[str, ...]


def _preview(value: str, limit: int = 12) -> str:
    """把使用者輸入截短再回顯，避免超長參數撐破版面。"""
    text = (value or "").replace("\n", " ").replace("\r", " ").strip()
    return text if len(text) <= limit else f"{text[:limit]}…"


def parse_query(args) -> Query:
    """把 query string 收斂成白名單後的安全參數；非法值一律回退並留下提示。"""
    notices: list[str] = []

    selected: list[str] = []
    invalid: list[str] = []
    for raw in args.getlist("city"):
        key = (raw or "").strip()
        if not key:
            continue
        if key in CITIES:
            if key not in selected:
                selected.append(key)
        elif key not in invalid:
            invalid.append(key)

    raw_city_count = len([value for value in args.getlist("city") if (value or "").strip()])
    if not selected:
        selected = [DEFAULT_CITY]
        if invalid:
            notices.append(
                f"縣市參數無效（{'、'.join(_preview(key) for key in invalid[:3])}），"
                f"已顯示 {CITIES[DEFAULT_CITY]['name_tw']}。"
            )
        elif raw_city_count == 0 and args.getlist("city"):
            notices.append(f"未選擇任何縣市，已顯示 {CITIES[DEFAULT_CITY]['name_tw']}。")
    elif invalid:
        notices.append(f"已忽略無效縣市：{'、'.join(_preview(key) for key in invalid[:3])}。")

    dropped: list[str] = []
    if len(selected) > MAX_CITIES:
        dropped = selected[MAX_CITIES:]
        selected = selected[:MAX_CITIES]

    # 順序正規化：同城市不同順序命中同一快取，圖例與色線也固定
    selected = [key for key in CITIES if key in set(selected)]
    if dropped:
        notices.append(
            f"最多同時比較 {MAX_CITIES} 個縣市，已保留 "
            f"{'、'.join(CITIES[key]['name_tw'] for key in selected)}，"
            f"忽略 {'、'.join(CITIES[key]['name_tw'] for key in dropped)}。"
        )

    raw_days = args.get("days")
    if raw_days is None or not raw_days.strip():
        days = DEFAULT_DAYS
    else:
        # 只接受 ASCII 整數：int() 會放行 "1_0"、全形 "１"、阿拉伯 "٣"，一律視為非法
        raw_value = raw_days.strip()
        if not re.fullmatch(r"[0-9]+", raw_value):
            days = DEFAULT_DAYS
            notices.append(
                f"天數「{_preview(raw_value)}」必須是 {DAYS_MIN}–{DAYS_MAX} 的整數，"
                f"已改用預設 {DEFAULT_DAYS} 天。"
            )
        else:
            requested = int(raw_value)
            days = max(DAYS_MIN, min(DAYS_MAX, requested))
            if days != requested:
                notices.append(f"天數僅支援 {DAYS_MIN}–{DAYS_MAX} 天，已調整為 {days} 天。")

    raw_mode = (args.get("mode") or "").strip().lower()
    default_mode = "max" if len(selected) > 1 else "both"
    if raw_mode in MODES:
        mode = raw_mode
    else:
        mode = default_mode
        if raw_mode:
            notices.append(f"未知比較模式「{raw_mode[:12]}」，已改用預設模式。")

    raw_variant = (args.get("variant") or "").strip().lower()
    if raw_variant in VARIANTS:
        variant = raw_variant
    else:
        variant = AUTO_VARIANT
        if raw_variant and raw_variant != AUTO_VARIANT:
            notices.append(f"未知版面「{raw_variant[:12]}」，已改用自動版面。")

    refresh = (args.get("refresh") or "").strip().lower() in {"1", "true", "yes", "on"}

    return Query(tuple(selected), days, mode, variant, refresh, tuple(notices))


# --------------------------------------------------------------------------- #
# 快取
# --------------------------------------------------------------------------- #
@dataclass
class DataEntry:
    cities: tuple[str, ...]
    days: int
    frames: tuple[weather_fetcher.CitySeries, ...]
    fetched_at: datetime
    failures: dict[str, str]


_data_cache: dict[tuple[tuple[str, ...], int], DataEntry] = {}
_render_cache: dict[tuple[tuple[str, ...], int, str, str], dict] = {}
_key_locks: dict[tuple[tuple[str, ...], int], threading.Lock] = {}
_failure_cache: dict[tuple[tuple[str, ...], int], tuple[datetime, str]] = {}
_cache_lock = threading.Lock()
_render_lock = threading.Lock()  # Matplotlib pyplot 全域狀態非執行緒安全，繪圖序列化

fetch_calls = 0  # 測試與 log 用的外部 API 呼叫計數


def _key_lock(key: tuple[tuple[str, ...], int]) -> threading.Lock:
    with _cache_lock:
        lock = _key_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _key_locks[key] = lock
        return lock


def _now() -> datetime:
    return datetime.now(TIMEZONE)


def _is_fresh(entry: DataEntry) -> bool:
    return (_now() - entry.fetched_at).total_seconds() < CACHE_TTL_SECONDS


def reset_runtime_state() -> None:
    """清空記憶體快取並移除舊圖（服務啟動時呼叫）。"""
    global fetch_calls
    with _cache_lock:
        _data_cache.clear()
        _render_cache.clear()
        _key_locks.clear()
        _failure_cache.clear()
        fetch_calls = 0
    os.makedirs(STATIC_FOLDER, exist_ok=True)
    for name in os.listdir(STATIC_FOLDER):
        if name == "current_forecast.png" or IMAGE_PATTERN.match(name):
            try:
                os.remove(os.path.join(STATIC_FOLDER, name))
            except OSError:
                app.logger.warning("無法刪除舊圖 %s", name)


def prune_static(limit: int | None = None) -> None:
    """只保留最近使用的 N 張 PNG，避免 static/ 無限膨脹。"""
    limit = MAX_CACHED_IMAGES if limit is None else limit
    try:
        names = [name for name in os.listdir(STATIC_FOLDER) if IMAGE_PATTERN.match(name)]
    except FileNotFoundError:
        return
    if len(names) <= limit:
        return
    files = sorted(names, key=lambda name: os.path.getmtime(os.path.join(STATIC_FOLDER, name)))
    for name in files[: len(names) - limit]:
        try:
            os.remove(os.path.join(STATIC_FOLDER, name))
        except OSError:
            app.logger.warning("無法清理圖檔 %s", name)


def load_data(query: Query) -> tuple[DataEntry | None, str, str | None]:
    """回傳 (資料, 狀態, 失敗原因)。狀態為 fresh / cached / stale / error。

    同一個 (cities, days) 的冷啟動請求會排隊（single-flight），避免併發時
    對免費 API 重複呼叫與重複重繪。
    """
    global fetch_calls
    key = (query.cities, query.days)
    with _cache_lock:
        cached = _data_cache.get(key)

    if cached is not None and not query.refresh and _is_fresh(cached):
        return cached, "cached", None

    started = _now()
    with _key_lock(key):
        with _cache_lock:
            cached = _data_cache.get(key)
            failure = _failure_cache.get(key)
        # 若在排隊期間別的請求已經完成抓取（fetched_at >= 開始等待時間）就直接沿用，
        # 讓併發的冷啟／refresh 只打一次 API；循序操作仍會真的重新抓取。
        if cached is not None and _is_fresh(cached):
            if not query.refresh or cached.fetched_at >= started:
                return cached, "cached", None

        # 失敗冷卻：剛失敗過的 key 在冷卻時間內不再重試（含手動 refresh）
        if failure is not None:
            elapsed = (started - failure[0]).total_seconds()
            if elapsed < RETRY_COOLDOWN_SECONDS:
                wait = max(1, int(RETRY_COOLDOWN_SECONDS - elapsed))
                reason = f"{failure[1]}（{wait} 秒後才會再嘗試）"
                if cached is not None:
                    return cached, "stale", reason
                return None, "error", reason

        targets = [{"key": city_key, **CITIES[city_key]} for city_key in query.cities]
        with _cache_lock:
            fetch_calls += 1
        app.logger.info("呼叫 Open-Meteo：cities=%s days=%s", ",".join(query.cities), query.days)
        try:
            frames, failures = weather_fetcher.fetch_many(targets, query.days)
        except Exception as exc:  # 外部服務邊界：任何未預期錯誤都要降級而非 500
            app.logger.exception("抓取氣象資料失敗")
            frames, failures = [], {
                city_key: f"氣象服務暫時無法使用（{type(exc).__name__}）" for city_key in query.cities
            }

        if frames:
            entry = DataEntry(
                cities=query.cities,
                days=query.days,
                frames=tuple(frames),
                fetched_at=_now(),
                failures=failures,
            )
            with _cache_lock:
                _data_cache[key] = entry
                _failure_cache.pop(key, None)
                for stale_key in [
                    item for item in _render_cache if item[0] == key[0] and item[1] == key[1]
                ]:
                    _render_cache.pop(stale_key, None)
            return entry, "fresh", None

    reason = "；".join(dict.fromkeys(failures.values())) or "無法取得任何縣市資料"
    with _cache_lock:
        _failure_cache[key] = (_now(), reason)
    if cached is not None:
        return cached, "stale", reason
    return None, "error", reason


def image_filename(cities: tuple[str, ...], days: int, mode: str, variant: str) -> str:
    """檔名帶 city + days + mode + variant，避免併發請求互相覆寫。"""
    tag = re.sub(r"[^A-Za-z0-9_-]", "", "-".join(cities))
    return f"forecast_{tag}_{days}d_{mode}_{variant}.png"


def ensure_image(entry: DataEntry, mode: str, variant: str) -> dict | None:
    """命中渲染快取就回傳既有 PNG，否則重繪；回傳 {filename, stamp}。"""
    key = (entry.cities, entry.days, mode, variant)
    filename = image_filename(entry.cities, entry.days, mode, variant)
    path = os.path.join(STATIC_FOLDER, filename)

    with _cache_lock:
        record = _render_cache.get(key)
    if record and os.path.exists(path):
        return record

    with _render_lock:
        with _cache_lock:
            record = _render_cache.get(key)
        if record and os.path.exists(path):
            return record
        weather_fetcher.plot_temperature_trend(
            list(entry.frames), path, variant=variant, mode=mode
        )
        record = {"filename": filename, "stamp": int(time.time() * 1000)}
        with _cache_lock:
            _render_cache[key] = record
        app.logger.info("產生圖表 %s", filename)

    prune_static()
    return record


# --------------------------------------------------------------------------- #
# 畫面需要的衍生資訊
# --------------------------------------------------------------------------- #
def _temperature(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if number != number:  # NaN
        return "—"
    return f"{number:.1f}°C"


def build_summary(entry: DataEntry, comparison: dict | None) -> dict:
    """v1.5 摘要卡：今日各市高／低溫 + 單市的一週走向。"""
    first = entry.frames[0].df
    day = insights.format_day(first["Date"].iloc[0]) if len(first) else ""
    rows = [
        {
            "name": frame.name_tw,
            "max": _temperature(frame.df["Max Temp"].iloc[0]) if len(frame.df) else "—",
            "min": _temperature(frame.df["Min Temp"].iloc[0]) if len(frame.df) else "—",
        }
        for frame in entry.frames
    ]
    trend = None
    if comparison is None and len(first) > 1:
        trend = (
            f"{insights.format_day(first['Date'].iloc[0])} {_temperature(first['Max Temp'].iloc[0])}"
            f" → {insights.format_day(first['Date'].iloc[-1])} {_temperature(first['Max Temp'].iloc[-1])}"
        )
    return {"day": day, "rows": rows, "trend": trend}


def build_status(state: str, entry: DataEntry | None, error: str | None) -> dict:
    labels = {
        "fresh": "最新抓取",
        "cached": "快取命中（有效期內）",
        "stale": "非最新資料",
        "error": "資料取得失敗",
    }
    ttl_minutes = max(1, CACHE_TTL_SECONDS // 60)
    status = {
        "state": state,
        "label": labels.get(state, "未知狀態"),
        "error": error,
        "fetched_at": entry.fetched_at.strftime("%Y-%m-%d %H:%M") if entry else None,
        "timezone": TIMEZONE_NAME,
        "ttl_minutes": ttl_minutes,
        "age_minutes": None,
        "remaining_minutes": None,
        "detail": "",
    }
    if entry is not None:
        age = max(0, int((_now() - entry.fetched_at).total_seconds() // 60))
        status["age_minutes"] = age
        status["remaining_minutes"] = max(0, ttl_minutes - age)

    if state == "fresh":
        status["detail"] = f"剛剛向 Open-Meteo 取得資料，{ttl_minutes} 分鐘內重複瀏覽不會再呼叫 API。"
    elif state == "cached":
        status["detail"] = (
            f"{status['age_minutes']} 分鐘前取得，快取效期剩 {status['remaining_minutes']} 分鐘。"
        )
    elif state == "stale":
        status["detail"] = f"暫時無法更新（{error}）。以下為 {status['fetched_at']} 取得的舊資料，非最新。"
    elif state == "error":
        status["detail"] = f"{error}。目前沒有任何可顯示的快取資料。"
    return status


# --------------------------------------------------------------------------- #
# 路由
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    query = parse_query(request.args)
    entry, state, error = load_data(query)

    images: dict[str, dict] = {}
    render_error = None
    insight_items: list[dict] = []
    comparison = None
    summary = None
    missing = dict(entry.failures) if entry else {}

    if entry is not None:
        wanted = VARIANTS if query.variant == AUTO_VARIANT else (query.variant,)
        for variant in wanted:
            try:
                record = ensure_image(entry, query.mode, variant)
            except Exception as exc:  # 繪圖失敗屬 I/O 邊界，需顯示而非 500
                app.logger.exception("繪圖失敗：%s", exc)
                render_error = f"圖表產生失敗：{exc}"
                continue
            if record:
                images[variant] = record

        if len(entry.frames) == 1:
            insight_items = insights.compute_insights(entry.frames[0].df)
        else:
            comparison = insights.compute_comparison(list(entry.frames))
        summary = build_summary(entry, comparison)

    status = build_status(state, entry, error)
    if render_error:
        status["state"] = "stale" if entry is not None else "error"
        status["label"] = "圖表產生失敗"
        status["detail"] = f"{render_error}，可點「立即更新」重試。"

    # alt 文字以「實際出圖」的縣市為準，避免列出取不到的縣市
    chart_names = [frame.name_tw for frame in entry.frames] if entry else []
    if len(chart_names) == 1:
        alt_text = f"{chart_names[0]} {query.days} 日氣溫預報圖"
    elif chart_names:
        alt_text = f"{'、'.join(chart_names)} {query.days} 日氣溫對比圖"
    else:
        alt_text = f"{query.days} 日氣溫預報圖（目前無可顯示資料）"
    if status["fetched_at"] and chart_names:
        alt_text = f"{alt_text}，資料時間 {status['fetched_at']}（{TIMEZONE_NAME}）"

    retry_url = url_for(
        "index",
        city=list(query.cities),
        days=query.days,
        mode=query.mode,
        variant=query.variant,
        refresh="1",
    )

    return render_template(
        "index.html",
        cities=CITIES,
        selected_cities=query.cities,
        selected_days=query.days,
        mode=query.mode,
        variant=query.variant,
        notices=query.notices,
        status=status,
        images=images,
        alt_text=alt_text,
        insights=insight_items,
        comparison=comparison,
        summary=summary,
        missing=missing,
        retry_url=retry_url,
        server_time=datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S"),
    )


reset_runtime_state()


if __name__ == "__main__":
    # port / debug 可用環境變數覆寫，避免在正式環境硬編碼開 debug
    app.run(
        host=os.environ.get("WEATHER_HOST", "127.0.0.1"),
        port=int(os.environ.get("WEATHER_PORT", os.environ.get("PORT", "5000"))),
        debug=os.environ.get("WEATHER_DEBUG", "").lower() in {"1", "true", "yes"},
    )
