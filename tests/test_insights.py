"""compute_insights / format_day 的單元測試（免網路、免 Flask）。"""

import pandas as pd
import pytest

from insights import compute_insights, format_day


def make_df(dates, highs, lows):
    return pd.DataFrame({"Date": dates, "Max Temp": highs, "Min Temp": lows})


def test_format_day_accepts_iso_string_and_timestamp():
    assert format_day("2026-12-25") == "12/25"
    assert format_day(pd.Timestamp("2026-01-02")) == "01/02"
    assert format_day(None) == ""


def test_single_day_degrades_without_hottest_coldest_duplicates():
    df = make_df(["2026-12-25"], [28.1], [21.3])
    items = compute_insights(df)
    assert len(items) == 1
    assert items[0]["key"] == "single_day"
    assert "28.1" in items[0]["text"] and "21.3" in items[0]["text"]
    assert "最熱" not in items[0]["text"] and "最冷" not in items[0]["text"]


def test_all_null_returns_empty():
    df = make_df(["2026-12-25", "2026-12-26"], [None, None], [None, None])
    assert compute_insights(df) == []


def test_empty_dataframe_returns_empty():
    assert compute_insights(pd.DataFrame(columns=["Date", "Max Temp", "Min Temp"])) == []
    assert compute_insights(None) == []


def test_five_day_items_are_consistent_and_free_of_nan():
    df = make_df(
        ["2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29"],
        [20.6, 12.6, 13.1, 21.0, 24.3],
        [12.6, 10.2, 8.3, 8.4, 13.7],
    )
    items = compute_insights(df)
    texts = " ".join(item["text"] for item in items)
    assert "nan" not in texts.lower()
    assert len(items) <= 4
    assert items[0]["key"] == "hottest"
    assert "12/29" in items[0]["text"] and "24.3" in items[0]["text"]
    assert items[1]["key"] == "coldest"
    assert "12/26" in items[1]["text"] and "12.6" in items[1]["text"]

    diurnal = next(item for item in items if item["key"] == "diurnal")
    assert "12/28" in diurnal["text"] and "12.6" in diurnal["text"]

    next_day = next(item for item in items if item["key"] == "next_day")
    assert "降 8.0" in next_day["text"]


def test_none_values_are_skipped_not_rendered_as_nan():
    df = make_df(
        ["2026-12-25", "2026-12-26", "2026-12-27"],
        [25.0, None, 30.0],
        [None, 20.0, 22.0],
    )
    items = compute_insights(df)
    texts = " ".join(item["text"] for item in items)
    assert "nan" not in texts.lower()
    assert items[0]["key"] == "hottest" and "30.0" in items[0]["text"]
    # 首日高溫缺值 → 不做「首日→次日」的誤導比較
    assert all(item["key"] != "next_day" for item in items)


def test_flat_temperatures_use_neutral_wording():
    df = make_df(["2026-12-25", "2026-12-26"], [25.0, 25.0], [18.0, 17.0])
    items = compute_insights(df)
    assert items[0]["key"] == "flat"
    assert "持平" in items[0]["text"]


def test_two_days_have_at_most_four_items():
    df = make_df(["2026-12-25", "2026-12-26"], [20.0, 27.0], [12.0, 18.0])
    items = compute_insights(df)
    assert 1 <= len(items) <= 4
    assert {item["key"] for item in items} >= {"hottest", "coldest", "next_day"}


@pytest.mark.parametrize("days", [1, 2, 3, 7])
def test_item_count_never_exceeds_limit(days):
    dates = [f"2026-12-{25 + index:02d}" for index in range(days)]
    highs = [20.0 + index for index in range(days)]
    lows = [15.0 + index for index in range(days)]
    items = compute_insights(make_df(dates, highs, lows))
    assert 1 <= len(items) <= 4
