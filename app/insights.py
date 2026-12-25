"""純函式模組：把氣溫 DataFrame 轉成可讀的一週洞察與跨縣市差異。

只依賴 pandas，不碰 Flask、不碰網路，方便單元測試（見 tests/test_insights.py）。
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

import pandas as pd

DAY_FORMAT = "%m/%d"
MAX_ITEMS = 4


def format_day(value: Any) -> str:
    """把日期（字串／Timestamp／date）格式化成與圖表 x 軸一致的 M/D。"""
    if value is None:
        return ""
    try:
        stamp = pd.Timestamp(value)
    except (TypeError, ValueError):
        return str(value)
    if pd.isna(stamp):
        return ""
    return stamp.strftime(DAY_FORMAT)


def _clean(value: Any) -> float | None:
    """把 NaN / None / 非數字收斂成 None，避免文案出現 nan。"""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _rows(df: pd.DataFrame | None) -> list[tuple[str, float | None, float | None]]:
    """抽出 (日期, 最高溫, 最低溫) 序列；缺欄位或缺值都以 None 表示。"""
    if df is None or len(df) == 0:
        return []
    dates: Iterable[Any] = df["Date"] if "Date" in df.columns else []
    highs: Iterable[Any] = df["Max Temp"] if "Max Temp" in df.columns else []
    lows: Iterable[Any] = df["Min Temp"] if "Min Temp" in df.columns else []
    dates, highs, lows = list(dates), list(highs), list(lows)
    rows: list[tuple[str, float | None, float | None]] = []
    for index, day in enumerate(dates):
        label = format_day(day)
        if not label:
            continue
        high = _clean(highs[index]) if index < len(highs) else None
        low = _clean(lows[index]) if index < len(lows) else None
        rows.append((label, high, low))
    return rows


def compute_insights(
    df: pd.DataFrame | None,
    *,
    city_name: str | None = None,
    max_items: int = MAX_ITEMS,
) -> list[dict[str, str]]:
    """回傳 1–4 條可被圖表驗證的短句；資料不足時回空 list。

    規則（皆以最高溫為主，與圖表一致）：
    最熱日、最冷日、單日最大日夜溫差、首日→次日升降溫，全週高溫差為備援。
    """
    rows = _rows(df)
    if not rows:
        return []

    highs = [(day, high) for day, high, _ in rows if high is not None]
    items: list[dict[str, str]] = []

    if len(rows) == 1:
        day, high, low = rows[0]
        parts = []
        if high is not None:
            parts.append(f"高溫 {high:.1f}°C")
        if low is not None:
            parts.append(f"低溫 {low:.1f}°C")
        if not parts:
            return []
        text = f"{day} " + "、".join(parts)
        if city_name:
            text = f"{city_name} {text}"
        return [{"key": "single_day", "label": "當日", "text": text}]

    if highs:
        hottest = max(highs, key=lambda row: row[1])
        coldest = min(highs, key=lambda row: row[1])
        if abs(hottest[1] - coldest[1]) < 0.05:
            items.append(
                {"key": "flat", "label": "氣溫", "text": f"整週最高溫持平於 {hottest[1]:.1f}°C"}
            )
        else:
            items.append(
                {"key": "hottest", "label": "最熱", "text": f"{hottest[0]} 最熱，高溫 {hottest[1]:.1f}°C"}
            )
            items.append(
                {"key": "coldest", "label": "最冷", "text": f"{coldest[0]} 最冷，高溫 {coldest[1]:.1f}°C"}
            )

    diurnal = [(day, high - low, high, low) for day, high, low in rows if high is not None and low is not None]
    if diurnal:
        day, spread, high, low = max(diurnal, key=lambda row: row[1])
        items.append(
            {
                "key": "diurnal",
                "label": "日夜溫差",
                "text": f"{day} 日夜溫差最大 {spread:.1f}°C（{high:.1f} / {low:.1f}）",
            }
        )

    if len(rows) >= 2 and rows[0][1] is not None and rows[1][1] is not None:
        first_day, first_high = rows[0][0], rows[0][1]
        second_day, second_high = rows[1][0], rows[1][1]
        delta = second_high - first_high
        if abs(delta) < 0.05:
            text = f"{second_day} 與 {first_day} 高溫相同（{second_high:.1f}°C）"
        elif delta > 0:
            text = f"{second_day} 較 {first_day} 升 {delta:.1f}°C"
        else:
            text = f"{second_day} 較 {first_day} 降 {abs(delta):.1f}°C"
        items.append({"key": "next_day", "label": "隔日變化", "text": text})

    if highs and len(items) < max_items:
        week_range = max(high for _, high in highs) - min(high for _, high in highs)
        if week_range >= 0.05:
            items.append(
                {"key": "week_range", "label": "本週高溫差", "text": f"本週高溫差 {week_range:.1f}°C"}
            )

    return items[:max_items]


def compute_comparison(series: Sequence[Any]) -> dict[str, Any] | None:
    """找出多縣市之間「單日最大高溫差」的日期與兩端城市。

    series 只需要具備 ``name_tw`` 與 ``df`` 兩個屬性（duck typing），
    因此不需匯入繪圖或 Flask 模組即可測試。
    """
    prepared: list[tuple[str, dict[str, float]]] = []
    for item in series or []:
        df = getattr(item, "df", None)
        name = getattr(item, "name_tw", None)
        if not name or df is None or len(df) == 0:
            continue
        day_map = {day: high for day, high, _ in _rows(df) if high is not None}
        if day_map:
            prepared.append((name, day_map))

    if len(prepared) < 2:
        return None

    days: list[str] = []
    for _, day_map in prepared:
        for day in day_map:
            if day not in days:
                days.append(day)
    days.sort(key=lambda day: pd.Timestamp(f"2000/{day}"))

    best: dict[str, Any] | None = None
    for day in days:
        values = [(name, day_map[day]) for name, day_map in prepared if day in day_map]
        if len(values) < 2:
            continue
        warm = max(values, key=lambda pair: pair[1])
        cool = min(values, key=lambda pair: pair[1])
        diff = warm[1] - cool[1]
        if best is None or diff > best["value"]:
            best = {
                "value": round(diff, 1),
                "date": day,
                "warm": {"name": warm[0], "temp": warm[1]},
                "cool": {"name": cool[0], "temp": cool[1]},
            }

    if best is None:
        return None

    best["text"] = (
        f"本週最大單日高溫差 {best['value']:.1f}°C"
        f"（{best['date']} {best['warm']['name']} {best['warm']['temp']:.1f}°C / "
        f"{best['cool']['name']} {best['cool']['temp']:.1f}°C）"
    )
    return best
