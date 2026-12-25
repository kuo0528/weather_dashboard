"""資料層與繪圖層：Open-Meteo 抓取、CSV 輸出、Matplotlib 折線圖。

設計要點：
- 所有對外請求都有 connect/read 分離的 timeout，且只對 429 / 5xx / 網路錯誤做有限重試。
- 失敗一律拋出 WeatherFetchError 子類，讓路由層能分類顯示，而不是靜默回 None。
- 繪圖使用 Agg 後端並在結束時關閉 figure，避免 Flask 長跑下記憶體累積。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Sequence

import matplotlib

matplotlib.use("Agg")  # 非互動後端，必須在 import pyplot 之前設定
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import requests  # noqa: E402
from matplotlib import font_manager  # noqa: E402

from insights import format_day  # noqa: E402

API_URL = "https://api.open-meteo.com/v1/forecast"
TIMEZONE = "Asia/Taipei"

# 逾時與重試參數（行動網路太短會誤判失敗，太長會拖住首屏）
CONNECT_TIMEOUT = 3.0
READ_TIMEOUT = 8.0
MAX_RETRIES = 2
BACKOFF_BASE_SECONDS = 0.5
RETRY_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

# 字型 fallback 鏈：Linux 容器優先 Noto CJK，Windows/macOS 仍可命中原本的字型
FONT_CANDIDATES = (
    "Microsoft JhengHei",
    "Microsoft YaHei",
    "PingFang TC",
    "Heiti TC",
    "Noto Sans CJK TC",
    "Noto Sans TC",
    "Noto Sans CJK SC",
    "Noto Sans CJK",
    "Noto Sans CJK JP",
    "Source Han Sans TC",
    "WenQuanYi Zen Hei",
    "WenQuanYi Micro Hei",
    "SimHei",
)

# 圖表文案（中文化）
TITLE_SUFFIX_SINGLE = "日氣溫預報趨勢"
TITLE_SUFFIX_MULTI = "日氣溫對比"
LABEL_X = "日期"
LABEL_Y = "氣溫（°C）"
LABEL_MAX = "最高溫"
LABEL_MIN = "最低溫"

SINGLE_MAX_COLOR = "#FF5733"
SINGLE_MIN_COLOR = "#33B5E5"

# 顏色固定對應城市（不隨選擇順序改變）；取 Okabe-Ito 色盲友善色系並搭配不同 marker
CITY_STYLES = {
    "Taipei": ("#0072B2", "o"),
    "NewTaipei": ("#E69F00", "s"),
    "Taoyuan": ("#56B4E9", "^"),
    "Taichung": ("#009E73", "D"),
    "Tainan": ("#CC79A7", "v"),
    "Kaohsiung": ("#D55E00", "P"),
    "Keelung": ("#5D3A9B", "X"),
    "Hsinchu": ("#117733", "*"),
    "Chiayi": ("#882255", "h"),
    "Hualien": ("#44AA99", "<"),
    "Taitung": ("#332288", ">"),
    "Yilan": ("#999933", "p"),
}
FALLBACK_STYLE = ("#666666", "o")

VARIANT_STYLES = {
    "desktop": {
        "figsize": (10.0, 6.0),
        "dpi": 100,
        "title_size": 16,
        "axis_size": 12,
        "tick_size": 10,
        "annot_size": 9,
        "marker_size": 6,
        "line_width": 2.0,
    },
    "mobile": {
        # 手機版不用 CSS 縮放大圖，而是直接輸出約 375 CSS px 寬的高密度小圖，
        # 讓字級在手機上仍可讀（741×646 實體像素，顯示寬度約 375）。
        "figsize": (3.9, 3.4),
        "dpi": 190,
        "title_size": 13,
        "axis_size": 11,
        "tick_size": 10,
        "annot_size": 9,
        "marker_size": 5,
        "line_width": 1.8,
    },
}


# --------------------------------------------------------------------------- #
# 錯誤類型
# --------------------------------------------------------------------------- #
class WeatherFetchError(Exception):
    """氣象資料取得失敗的基底例外，route 層依 reason / user_message 顯示。"""

    reason = "unknown"

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status

    @property
    def user_message(self) -> str:
        return "氣象資料取得失敗"


class UpstreamTimeoutError(WeatherFetchError):
    reason = "timeout"

    @property
    def user_message(self) -> str:
        return "連線氣象服務逾時，請稍後再試"


class UpstreamConnectionError(WeatherFetchError):
    reason = "connection"

    @property
    def user_message(self) -> str:
        return "無法連線至氣象服務（Open-Meteo），請確認網路狀態"


class UpstreamStatusError(WeatherFetchError):
    reason = "http"

    @property
    def user_message(self) -> str:
        if self.status == 429:
            return "已達氣象服務呼叫頻率上限（HTTP 429），請稍後再試"
        return f"氣象服務回應異常（HTTP {self.status}）"


class UpstreamPayloadError(WeatherFetchError):
    reason = "payload"

    @property
    def user_message(self) -> str:
        return "氣象服務回傳資料格式異常，無法繪圖"


# --------------------------------------------------------------------------- #
# 字型設定
# --------------------------------------------------------------------------- #
def resolve_font_family(candidates: Sequence[str] = FONT_CANDIDATES) -> str:
    """回傳第一個實際安裝在系統上的中文字型家族名稱。

    Linux 的 fonts-noto-cjk 是 .ttc 集合檔，matplotlib 只會註冊第一個 face
    （通常是 Noto Sans CJK JP）；該 face 仍涵蓋繁體中文字形，故作為掃描備援。
    """
    available = {entry.name for entry in font_manager.fontManager.ttflist}
    for name in candidates:
        if name in available:
            return name
    for name in sorted(available):
        if "CJK" in name and "Sans" in name:
            return name
    return "sans-serif"


def configure_fonts() -> str:
    """設定 Matplotlib 全域字型，回傳實際選用的家族。"""
    family = resolve_font_family()
    plt.rcParams["font.sans-serif"] = [
        *[family],
        *[name for name in FONT_CANDIDATES if name != family],
        "DejaVu Sans",
    ]
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["axes.unicode_minus"] = False  # 負號顯示修正
    return family


ACTIVE_FONT = configure_fonts()


# --------------------------------------------------------------------------- #
# 資料抓取
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class CitySeries:
    """單一縣市的資料序列（key 用於配色，name_tw 用於圖例）。"""

    key: str
    name_tw: str
    df: pd.DataFrame


def _parse_daily(payload: object, city_name: str) -> pd.DataFrame:
    if not isinstance(payload, dict):
        raise UpstreamPayloadError(f"{city_name}: 回應不是 JSON 物件")
    daily = payload.get("daily")
    if not isinstance(daily, dict):
        raise UpstreamPayloadError(f"{city_name}: 缺少 daily 欄位")

    times = daily.get("time")
    highs = daily.get("temperature_2m_max")
    lows = daily.get("temperature_2m_min")
    if not (isinstance(times, list) and isinstance(highs, list) and isinstance(lows, list)):
        raise UpstreamPayloadError(f"{city_name}: daily 欄位型別不符")

    length = min(len(times), len(highs), len(lows))
    if length == 0:
        raise UpstreamPayloadError(f"{city_name}: 回傳資料為空")

    df = pd.DataFrame(
        {
            "Date": times[:length],
            "Max Temp": pd.to_numeric(pd.Series(highs[:length], dtype="object"), errors="coerce"),
            "Min Temp": pd.to_numeric(pd.Series(lows[:length], dtype="object"), errors="coerce"),
        }
    )
    if df[["Max Temp", "Min Temp"]].isna().all().all():
        raise UpstreamPayloadError(f"{city_name}: 回傳資料全為空值")
    return df


def fetch_weather_data(
    lat: float,
    lon: float,
    city_name: str,
    days: int = 5,
    *,
    session: requests.Session | None = None,
    sleep=time.sleep,
) -> pd.DataFrame:
    """取得單一地點逐日高低溫；失敗時拋出 WeatherFetchError 子類。"""
    url = API_URL
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "temperature_2m_max,temperature_2m_min",
        "timezone": TIMEZONE,
        "forecast_days": int(days),
    }
    http = session or requests
    last_error: WeatherFetchError | None = None

    for attempt in range(MAX_RETRIES + 1):
        try:
            response = http.get(url, params=params, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
        except requests.Timeout as exc:
            last_error = UpstreamTimeoutError(f"{city_name}: 請求逾時 ({exc})")
        except requests.RequestException as exc:
            last_error = UpstreamConnectionError(f"{city_name}: 連線失敗 ({exc})")
        else:
            status = getattr(response, "status_code", 0)
            if status == 200:
                try:
                    payload = response.json()
                except ValueError as exc:  # 壞 JSON
                    raise UpstreamPayloadError(f"{city_name}: JSON 解析失敗 ({exc})") from exc
                return _parse_daily(payload, city_name)
            if status in RETRY_STATUS_CODES:
                last_error = UpstreamStatusError(f"{city_name}: HTTP {status}", status=status)
            else:
                # 其餘 4xx（除 429）重試也不會成功
                raise UpstreamStatusError(f"{city_name}: HTTP {status}", status=status)

        if attempt < MAX_RETRIES:
            sleep(BACKOFF_BASE_SECONDS * (2**attempt))

    assert last_error is not None  # 迴圈至少執行一次
    raise last_error


def fetch_many(
    targets: Sequence[dict],
    days: int,
    *,
    session: requests.Session | None = None,
    sleep=time.sleep,
) -> tuple[list[CitySeries], dict[str, str]]:
    """序列抓取多個縣市；單一縣市失敗不影響其他縣市。

    回傳 (成功的序列, {失敗的 city key: 使用者可讀原因})。
    """
    frames: list[CitySeries] = []
    failures: dict[str, str] = {}
    for target in targets:
        key = target["key"]
        try:
            df = fetch_weather_data(
                target["lat"], target["lon"], target["name_tw"], days, session=session, sleep=sleep
            )
        except WeatherFetchError as exc:
            failures[key] = exc.user_message
            continue
        frames.append(CitySeries(key=key, name_tw=target["name_tw"], df=df))
    return frames, failures


def save_to_csv(df: pd.DataFrame, city_name: str, filename: str | None = None) -> str:
    """把資料寫成 CSV（雛形用途，非產品功能）。"""
    if filename is None:
        filename = f"{city_name.lower().replace(' ', '_')}_forecast.csv"
    df.to_csv(filename, index=False, encoding="utf-8-sig")
    return filename


# --------------------------------------------------------------------------- #
# 繪圖
# --------------------------------------------------------------------------- #
def _floats(column: pd.Series) -> list[float]:
    return [float("nan") if pd.isna(value) else float(value) for value in column]


def _style_for(key: str) -> tuple[str, str]:
    return CITY_STYLES.get(key, FALLBACK_STYLE)


def _day_labels(df: pd.DataFrame) -> list[str]:
    return [format_day(value) for value in df["Date"]]


def build_title(series: Sequence[CitySeries], days: int) -> str:
    if len(series) > 1:
        return f"{' vs '.join(item.name_tw for item in series)} {days} {TITLE_SUFFIX_MULTI}"
    return f"{series[0].name_tw} {days} {TITLE_SUFFIX_SINGLE}"


def plot_temperature_trend(
    series: Sequence[CitySeries],
    filename: str,
    *,
    variant: str = "desktop",
    mode: str = "both",
    title: str | None = None,
) -> str:
    """依 variant（desktop/mobile）與 mode（max/both）繪製折線圖並存成 PNG。

    - 單一縣市：沿用原版的紅／藍雙線與逐日標註，行為與 v1.2 一致。
    - 多縣市：固定城市配色，≥2 市時只標各市極值，避免 7 天 × 3 市 × 2 線的標籤爆炸。
    """
    usable = [item for item in series if item.df is not None and len(item.df) > 0]
    if not usable:
        raise ValueError("沒有可繪製的資料")

    style = VARIANT_STYLES.get(variant, VARIANT_STYLES["desktop"])
    multi = len(usable) > 1
    # 最擁擠的情境（手機 + 3 市 + 雙線）只標高溫極值，低溫靠虛線與圖例辨識
    dense = variant == "mobile" and len(usable) > 2
    days = max(len(item.df) for item in usable)

    fig, ax = plt.subplots(figsize=style["figsize"], dpi=style["dpi"])
    try:
        labels = _day_labels(usable[0].df)
        positions = list(range(len(labels)))

        for city_index, item in enumerate(usable):
            df = item.df
            x_values = list(range(len(df)))
            highs = _floats(df["Max Temp"])
            lows = _floats(df["Min Temp"])
            color, marker = _style_for(item.key)

            if not multi:
                ax.plot(
                    x_values,
                    highs,
                    marker="o",
                    color=SINGLE_MAX_COLOR,
                    linewidth=style["line_width"],
                    markersize=style["marker_size"],
                    label=LABEL_MAX,
                )
                ax.plot(
                    x_values,
                    lows,
                    marker="s",
                    color=SINGLE_MIN_COLOR,
                    linewidth=style["line_width"],
                    markersize=style["marker_size"],
                    label=LABEL_MIN,
                )
                _annotate_all(ax, x_values, highs, style["annot_size"], offset=10)
                _annotate_all(ax, x_values, lows, style["annot_size"], offset=-15)
                continue

            # 各市極值標註用遞增位移錯開，避免多市同一天數值接近時疊字
            stagger = city_index * (6 if dense else (11 if variant == "mobile" else 9))
            ax.plot(
                x_values,
                highs,
                marker=marker,
                color=color,
                linewidth=style["line_width"],
                markersize=style["marker_size"],
                label=item.name_tw if mode == "max" else f"{item.name_tw} {LABEL_MAX}",
            )
            if mode == "both":
                ax.plot(
                    x_values,
                    lows,
                    marker=marker,
                    color=color,
                    linewidth=style["line_width"] * 0.7,
                    linestyle="--",
                    alpha=0.65,
                    markersize=style["marker_size"] - 1,
                    label=f"{item.name_tw} {LABEL_MIN}",
                )
                _annotate_extreme(
                    ax,
                    x_values,
                    lows,
                    color,
                    style["annot_size"],
                    highest=False,
                    offset=-15 - stagger,
                    skip=dense,
                )
            _annotate_extreme(
                ax, x_values, highs, color, style["annot_size"], highest=True, offset=11 + stagger
            )

        ax.set_xticks(positions)
        ax.set_xticklabels(labels, fontsize=style["tick_size"])
        ax.set_xlabel(LABEL_X, fontsize=style["axis_size"])
        ax.set_ylabel(LABEL_Y, fontsize=style["axis_size"])
        ax.set_title(title or build_title(usable, days), fontsize=style["title_size"], pad=14)
        ax.grid(True, linestyle="--", alpha=0.5)
        ax.set_axisbelow(True)
        ax.margins(x=0.06, y=0.20 if dense else 0.28)

        if multi and dense:
            # 最擁擠情境（手機 + 3 市 + 雙線）把圖例移到整張圖下方，
            # 用手動邊界而非 tight_layout，避免圖例壓到刻度與軸標題
            handles, legend_labels = ax.get_legend_handles_labels()
            fig.subplots_adjust(left=0.14, right=0.98, top=0.84, bottom=0.32)
            fig.legend(
                handles,
                legend_labels,
                loc="lower center",
                ncol=3,
                fontsize=style["tick_size"] - 2,
                frameon=False,
                bbox_to_anchor=(0.5, 0.0),
            )
        elif multi:
            ax.legend(
                fontsize=style["tick_size"] - 1,
                framealpha=1.0,
                facecolor="white",
                edgecolor="#dfe3e8",
                ncol=2 if mode == "both" else len(usable),
                loc="best",
                borderaxespad=0.3,
            )
            fig.tight_layout()
        else:
            ax.legend(fontsize=style["tick_size"], framealpha=0.9, loc="best")
            fig.tight_layout()
        directory = os.path.dirname(filename)
        if directory:
            os.makedirs(directory, exist_ok=True)
        fig.savefig(filename)
    finally:
        plt.close(fig)

    return filename


def _edge_alignment(index: int, total: int) -> tuple[str, int]:
    """端點標註改為靠內對齊，避免文字超出繪圖區被裁切。"""
    if index <= 0:
        return "left", 8
    if index >= total - 1:
        return "right", -8
    return "center", 0


def _annotate_all(ax, x_values, values, size, *, offset: int) -> None:
    for index, value in enumerate(values):
        if pd.isna(value):
            continue
        align, shift = _edge_alignment(index, len(values))
        ax.annotate(
            f"{value:.1f}°C",
            (x_values[index], value),
            textcoords="offset points",
            xytext=(shift, offset),
            ha=align,
            fontsize=size,
        )


def _annotate_extreme(
    ax, x_values, values, color, size, *, highest: bool, offset: int, skip: bool = False
) -> None:
    if skip:
        return
    candidates = [(index, value) for index, value in enumerate(values) if not pd.isna(value)]
    if not candidates:
        return
    index, value = (max if highest else min)(candidates, key=lambda pair: pair[1])
    align, shift = _edge_alignment(index, len(values))
    ax.annotate(
        f"{value:.1f}°C",
        (x_values[index], value),
        textcoords="offset points",
        xytext=(shift, offset),
        ha=align,
        fontsize=size,
        color=color,
        fontweight="bold" if highest else "normal",
    )


if __name__ == "__main__":  # 直接執行時的範例（維持可跑）
    try:
        frame = fetch_weather_data(25.033, 121.5654, "台北市", 5)
    except WeatherFetchError as error:
        print(f"取得資料失敗：{error.user_message}")
    else:
        save_to_csv(frame, "Taipei")
        plot_temperature_trend(
            [CitySeries(key="Taipei", name_tw="台北市", df=frame)], "temperature_trend.png"
        )
