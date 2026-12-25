"""compute_comparison（南北溫差結論）的單元測試。"""

from dataclasses import dataclass

import pandas as pd
import pytest

from insights import compute_comparison


@dataclass
class FakeSeries:
    key: str
    name_tw: str
    df: pd.DataFrame


def make_series(name, highs, lows=None, dates=None):
    dates = dates or [f"2026-12-{25 + index:02d}" for index in range(len(highs))]
    lows = lows or [None if value is None else value - 8 for value in highs]
    return FakeSeries(
        key=name,
        name_tw=name,
        df=pd.DataFrame({"Date": dates, "Max Temp": highs, "Min Temp": lows}),
    )


def test_single_city_returns_none():
    assert compute_comparison([make_series("台北市", [28.0, 29.0])]) is None
    assert compute_comparison([]) is None


def test_picks_largest_daily_difference_with_names_and_date():
    taipei = make_series("台北市", [31.2, 25.0, 28.0])
    kaohsiung = make_series("高雄市", [26.4, 24.5, 30.0])
    result = compute_comparison([taipei, kaohsiung])

    assert result is not None
    assert result["value"] == pytest.approx(4.8)
    assert result["date"] == "12/25"
    assert result["warm"]["name"] == "台北市"
    assert result["cool"]["name"] == "高雄市"
    assert result["text"].startswith("本週最大單日高溫差 4.8°C")
    assert "12/25" in result["text"]


def test_null_values_are_ignored_per_day():
    taipei = make_series("台北市", [None, 25.0, 28.0])
    kaohsiung = make_series("高雄市", [20.0, 21.0, 22.0])
    result = compute_comparison([taipei, kaohsiung])

    assert result is not None
    # 12/25 台北缺值 → 只剩 12/26（4.0）與 12/27（6.0）
    assert result["value"] == pytest.approx(6.0)
    assert result["date"] == "12/27"


def test_all_null_returns_none():
    taipei = make_series("台北市", [None, None])
    kaohsiung = make_series("高雄市", [None, None])
    assert compute_comparison([taipei, kaohsiung]) is None


def test_three_cities_pick_global_extremes():
    taipei = make_series("台北市", [30.0, 31.0])
    taichung = make_series("台中市", [27.0, 28.0])
    kaohsiung = make_series("高雄市", [25.0, 26.0])
    result = compute_comparison([taichung, kaohsiung, taipei])

    assert result["value"] == pytest.approx(5.0)
    assert result["warm"]["name"] == "台北市"
    assert result["cool"]["name"] == "高雄市"
