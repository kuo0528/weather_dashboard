"""請求硬化（timeout / 重試 / 錯誤分類）與繪圖輸出的單元測試。"""

import os

import pandas as pd
import pytest
import requests

import weather_fetcher as wf

PAYLOAD = {
    "daily": {
        "time": ["2026-12-25", "2026-12-26", "2026-12-27"],
        "temperature_2m_max": [20.6, 12.6, 13.1],
        "temperature_2m_min": [12.6, 10.2, 8.3],
    }
}


class FakeResponse:
    def __init__(self, status_code=200, payload=None, json_error=None):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error is not None:
            raise self._json_error
        return self._payload


class FakeSession:
    """依序回放預設回應；記錄每次呼叫的 timeout 參數。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        index = min(len(self.calls) - 1, len(self.responses) - 1)
        item = self.responses[index]
        if isinstance(item, Exception):
            raise item
        return item


def fetch(session):
    return wf.fetch_weather_data(25.0, 121.5, "台北市", 3, session=session, sleep=lambda _: None)


def test_success_returns_dataframe_and_uses_split_timeout():
    session = FakeSession([FakeResponse(payload=PAYLOAD)])
    df = fetch(session)

    assert list(df.columns) == ["Date", "Max Temp", "Min Temp"]
    assert len(df) == 3
    assert df["Max Temp"].iloc[0] == pytest.approx(20.6)
    assert session.calls[0]["timeout"] == (wf.CONNECT_TIMEOUT, wf.READ_TIMEOUT)
    assert session.calls[0]["params"]["timezone"] == "Asia/Taipei"
    assert session.calls[0]["params"]["forecast_days"] == 3


def test_retries_429_then_succeeds():
    sleeps = []
    session = FakeSession([FakeResponse(status_code=429), FakeResponse(payload=PAYLOAD)])
    df = wf.fetch_weather_data(25.0, 121.5, "台北市", 3, session=session, sleep=sleeps.append)

    assert len(df) == 3
    assert len(session.calls) == 2
    assert sleeps == [wf.BACKOFF_BASE_SECONDS]


def test_retries_5xx_until_limit_then_raises_status_error():
    sleeps = []
    session = FakeSession([FakeResponse(status_code=503)])
    with pytest.raises(wf.UpstreamStatusError) as excinfo:
        wf.fetch_weather_data(25.0, 121.5, "台北市", 3, session=session, sleep=sleeps.append)

    assert excinfo.value.status == 503
    assert "HTTP 503" in excinfo.value.user_message
    assert len(session.calls) == wf.MAX_RETRIES + 1
    assert sleeps == [wf.BACKOFF_BASE_SECONDS, wf.BACKOFF_BASE_SECONDS * 2]


def test_4xx_is_not_retried():
    session = FakeSession([FakeResponse(status_code=404)])
    with pytest.raises(wf.UpstreamStatusError) as excinfo:
        fetch(session)
    assert excinfo.value.status == 404
    assert len(session.calls) == 1


def test_timeout_is_classified_and_retried():
    session = FakeSession([requests.Timeout("read timed out")])
    with pytest.raises(wf.UpstreamTimeoutError) as excinfo:
        fetch(session)
    assert excinfo.value.reason == "timeout"
    assert "逾時" in excinfo.value.user_message
    assert len(session.calls) == wf.MAX_RETRIES + 1


def test_connection_error_is_classified():
    session = FakeSession([requests.ConnectionError("network down")])
    with pytest.raises(wf.UpstreamConnectionError) as excinfo:
        fetch(session)
    assert excinfo.value.reason == "connection"
    assert "無法連線" in excinfo.value.user_message


def test_broken_json_raises_payload_error_without_retry():
    session = FakeSession([FakeResponse(payload=None, json_error=ValueError("bad json"))])
    with pytest.raises(wf.UpstreamPayloadError):
        fetch(session)
    assert len(session.calls) == 1


def test_missing_daily_key_raises_payload_error():
    session = FakeSession([FakeResponse(payload={"hourly": {}})])
    with pytest.raises(wf.UpstreamPayloadError):
        fetch(session)


def test_all_null_temperatures_raise_payload_error():
    payload = {
        "daily": {
            "time": ["2026-12-25"],
            "temperature_2m_max": [None],
            "temperature_2m_min": [None],
        }
    }
    session = FakeSession([FakeResponse(payload=payload)])
    with pytest.raises(wf.UpstreamPayloadError):
        fetch(session)


def test_partial_null_is_accepted():
    payload = {
        "daily": {
            "time": ["2026-12-25", "2026-12-26"],
            "temperature_2m_max": [20.0, None],
            "temperature_2m_min": [None, 10.0],
        }
    }
    session = FakeSession([FakeResponse(payload=payload)])
    df = fetch(session)
    assert len(df) == 2
    assert pd.isna(df["Max Temp"].iloc[1])


def test_fetch_many_keeps_other_cities_when_one_fails(monkeypatch):
    def fake_fetch(lat, lon, name, days=5, **kwargs):
        if name == "高雄市":
            raise wf.UpstreamStatusError("boom", status=500)
        return wf._parse_daily(PAYLOAD, name)

    monkeypatch.setattr(wf, "fetch_weather_data", fake_fetch)
    frames, failures = wf.fetch_many(
        [
            {"key": "Taipei", "lat": 25.0, "lon": 121.5, "name_tw": "台北市"},
            {"key": "Kaohsiung", "lat": 22.6, "lon": 120.3, "name_tw": "高雄市"},
        ],
        3,
    )

    assert [frame.key for frame in frames] == ["Taipei"]
    assert "Kaohsiung" in failures
    assert "HTTP 500" in failures["Kaohsiung"]


def test_font_resolution_never_returns_empty():
    family = wf.resolve_font_family()
    assert isinstance(family, str) and family


@pytest.mark.parametrize("variant", ["desktop", "mobile"])
@pytest.mark.parametrize("mode", ["max", "both"])
def test_plot_writes_png_for_single_and_multi_city(tmp_path, variant, mode):
    df = pd.DataFrame(
        {
            "Date": ["2026-12-25", "2026-12-26", "2026-12-27"],
            "Max Temp": [31.2, 25.0, 28.4],
            "Min Temp": [22.0, 18.0, 20.0],
        }
    )
    single = tmp_path / f"single_{variant}_{mode}.png"
    wf.plot_temperature_trend(
        [wf.CitySeries("Taipei", "台北市", df)], str(single), variant=variant, mode=mode
    )
    assert single.exists() and single.stat().st_size > 1000

    multi = tmp_path / f"multi_{variant}_{mode}.png"
    wf.plot_temperature_trend(
        [wf.CitySeries("Taipei", "台北市", df), wf.CitySeries("Kaohsiung", "高雄市", df)],
        str(multi),
        variant=variant,
        mode=mode,
    )
    assert multi.exists() and multi.stat().st_size > 1000


def test_plot_rejects_empty_series(tmp_path):
    with pytest.raises(ValueError):
        wf.plot_temperature_trend([], str(tmp_path / "empty.png"))


def test_build_title_is_chinese_and_mentions_days():
    df = pd.DataFrame({"Date": ["2026-12-25"], "Max Temp": [20.0], "Min Temp": [10.0]})
    single = wf.build_title([wf.CitySeries("Taipei", "台北市", df)], 1)
    assert single == "台北市 1 日氣溫預報趨勢"
    multi = wf.build_title(
        [wf.CitySeries("Taipei", "台北市", df), wf.CitySeries("Kaohsiung", "高雄市", df)], 1
    )
    assert multi == "台北市 vs 高雄市 1 日氣溫對比"


def test_save_to_csv_writes_file(tmp_path):
    df = pd.DataFrame({"Date": ["2026-12-25"], "Max Temp": [20.0], "Min Temp": [10.0]})
    path = tmp_path / "taipei.csv"
    wf.save_to_csv(df, "Taipei", str(path))
    assert os.path.exists(path)
