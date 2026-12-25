"""Flask 路由層測試：參數白名單、快取、降級、多市疊圖、variant。

使用 Flask test_client + monkeypatch 假 API，不需先啟動 5000 埠、不需公網。
"""

import os
import re
import threading
from datetime import timedelta

import pandas as pd
import pytest
from werkzeug.datastructures import MultiDict

import app as app_module
import weather_fetcher

START_DAY = 25
HIGH_BASE = {
    "Taipei": 31.2,
    "Kaohsiung": 26.4,
    "Taichung": 28.0,
    "Tainan": 29.5,
    "Hualien": 27.1,
    "Keelung": 24.0,
}


def build_df(days: int, key: str = "Taipei") -> pd.DataFrame:
    base = HIGH_BASE.get(key, 25.0)
    dates = [f"2026-12-{START_DAY + index:02d}" for index in range(days)]
    highs = [round(base - index * 0.4, 1) for index in range(days)]
    lows = [round(base - 8 - index * 0.3, 1) for index in range(days)]
    return pd.DataFrame({"Date": dates, "Max Temp": highs, "Min Temp": lows})


@pytest.fixture
def env(monkeypatch, tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    monkeypatch.setattr(app_module, "STATIC_FOLDER", str(static))
    app_module.reset_runtime_state()
    app_module.app.config["TESTING"] = True

    calls: list[dict] = []
    state = {"failing": set()}

    def fake_fetch_many(targets, days, **kwargs):
        calls.append({"cities": [target["key"] for target in targets], "days": days})
        frames, failures = [], {}
        for target in targets:
            if target["key"] in state["failing"]:
                failures[target["key"]] = "無法連線至氣象服務（Open-Meteo），請確認網路狀態"
                continue
            frames.append(
                weather_fetcher.CitySeries(
                    target["key"], target["name_tw"], build_df(days, target["key"])
                )
            )
        return frames, failures

    monkeypatch.setattr(weather_fetcher, "fetch_many", fake_fetch_many)
    return {
        "client": app_module.app.test_client(),
        "calls": calls,
        "state": state,
        "static": static,
    }


def text_of(response) -> str:
    return response.get_data(as_text=True)


def test_index_renders_single_city_with_insights_and_status(env):
    response = env["client"].get("/")
    html = text_of(response)

    assert response.status_code == 200
    assert 'data-city="Taipei"' in html
    assert 'data-days="5"' in html
    assert 'data-status="fresh"' in html
    assert "最新抓取" in html
    assert "台北市 5 日氣溫預報" in html  # alt 文字
    assert 'class="chip"' in html
    assert "本週最大單日高溫差" not in html
    assert re.search(r"forecast_Taipei_5d_both_desktop\.png", html)
    assert re.search(r"forecast_Taipei_5d_both_mobile\.png", html)


def test_second_load_hits_cache_and_skips_api(env):
    env["client"].get("/")
    assert len(env["calls"]) == 1

    html = text_of(env["client"].get("/"))
    assert len(env["calls"]) == 1
    assert "快取命中" in html
    assert "分鐘前取得" in html


def test_refresh_bypasses_ttl(env):
    env["client"].get("/")
    caller = env["client"]
    before = text_of(caller.get("/?refresh=1"))
    assert len(env["calls"]) == 2
    assert "最新抓取" in before


def test_stale_cache_is_shown_with_explicit_warning(env):
    env["client"].get("/")
    key = (("Taipei",), 5)
    app_module._data_cache[key].fetched_at -= timedelta(hours=2)

    env["state"]["failing"].add("Taipei")
    html = text_of(env["client"].get("/?refresh=1"))

    assert "非最新資料" in html
    assert "暫時無法更新" in html
    assert re.search(r"forecast_Taipei_5d_both_desktop\.png", html)
    assert "2026-12-25" in html  # 仍顯示舊資料的資料時間


def test_error_state_without_cache_renders_200_and_no_broken_image(env):
    env["state"]["failing"].add("Taipei")
    response = env["client"].get("/")
    html = text_of(response)

    assert response.status_code == 200
    assert 'data-status="error"' in html
    assert "資料取得失敗" in html
    assert "重新嘗試" in html
    assert "forecast_" not in html
    assert "<img" not in html  # 無資料時不渲染圖片，避免破圖


@pytest.mark.parametrize(
    "query, expected_days",
    [
        ("days=abc", 5),
        ("days=3.5", 5),
        ("days=0", 1),
        ("days=99", 7),
        ("days=", 5),
        ("days=1_0", 5),
        ("days=%EF%BC%91", 5),  # 全形 １
        ("days=%D9%A3", 5),  # 阿拉伯 ٣
    ],
)
def test_invalid_days_fall_back_or_clamp(env, query, expected_days):
    response = env["client"].get(f"/?{query}")
    html = text_of(response)

    assert response.status_code == 200
    assert f'data-days="{expected_days}"' in html
    assert f"_{expected_days}d_" in html  # 檔名與實際出圖天數一致


def test_non_ascii_days_leave_a_notice(env):
    html = text_of(env["client"].get("/?days=1_0"))
    assert "必須是 1–7 的整數" in html


def test_overlong_city_value_is_truncated_in_notice(env):
    long_value = "A" * 200
    response = env["client"].get(f"/?city={long_value}")
    html = text_of(response)

    assert response.status_code == 200
    assert 'data-city="Taipei"' in html
    assert long_value not in html
    assert "A" * 12 + "…" in html


def test_alt_text_excludes_failed_city(env):
    env["state"]["failing"].add("Kaohsiung")
    html = text_of(env["client"].get("/?city=Taipei&city=Kaohsiung&days=3"))

    alt = re.search(r'alt="([^"]+)"', html).group(1)
    assert "台北市" in alt
    assert "高雄市" not in alt


def test_failed_fetch_is_cooled_down(env):
    env["state"]["failing"].add("Taipei")
    first = text_of(env["client"].get("/"))
    second = text_of(env["client"].get("/?refresh=1"))

    assert len(env["calls"]) == 1  # 冷卻期內不再重試
    assert "資料取得失敗" in first
    assert "秒後才會再嘗試" in second


def test_form_submit_returns_to_result_anchor(env):
    html = text_of(env["client"].get("/"))
    assert 'action="/#result"' in html
    assert 'id="result"' in html


def test_unknown_city_falls_back_to_taipei(env):
    response = env["client"].get("/?city=Nowhere")
    html = text_of(response)

    assert response.status_code == 200
    assert 'data-city="Taipei"' in html
    assert "縣市參數無效" in html
    assert "台北市" in html


def test_multi_city_defaults_to_max_mode_with_comparison(env):
    html = text_of(env["client"].get("/?city=Taipei&city=Kaohsiung&days=3"))
    assert 'data-mode="max"' in html
    assert "本週最大單日高溫差" in html
    assert "台北市" in html and "高雄市" in html
    assert 'class="chip"' not in html  # 疊圖模式不出現單市洞察
    assert re.search(r"forecast_Taipei-Kaohsiung_3d_max_desktop\.png", html)


def test_multi_city_is_capped_at_three_and_deduplicated(env):
    html = text_of(
        env["client"].get(
            "/?city=Taipei&city=Kaohsiung&city=Taichung&city=Tainan&city=Taipei"
        )
    )
    assert 'data-city="Taipei,Taichung,Kaohsiung"' in html
    assert "最多同時比較 3 個縣市" in html
    assert env["calls"][0]["cities"] == ["Taipei", "Taichung", "Kaohsiung"]


def test_city_order_does_not_break_cache_key(env):
    env["client"].get("/?city=Taipei&city=Kaohsiung&days=4")
    env["client"].get("/?city=Kaohsiung&city=Taipei&days=4")
    assert len(env["calls"]) == 1


def test_partial_failure_keeps_other_cities(env):
    env["state"]["failing"].add("Kaohsiung")
    html = text_of(env["client"].get("/?city=Taipei&city=Kaohsiung&days=3"))

    assert "高雄市：無法連線至氣象服務" in html
    assert re.search(r"forecast_Taipei-Kaohsiung_3d_max_desktop\.png", html)


def test_all_cities_failing_with_multi_select_returns_error_state(env):
    env["state"]["failing"].update({"Taipei", "Kaohsiung"})
    response = env["client"].get("/?city=Taipei&city=Kaohsiung")
    assert response.status_code == 200
    assert 'data-status="error"' in response.get_data(as_text=True)


def test_variant_mobile_renders_only_mobile_image(env):
    html = text_of(env["client"].get("/?variant=mobile"))
    assert 'data-variant="mobile"' in html
    assert re.search(r"forecast_Taipei_5d_both_mobile\.png", html)
    assert not re.search(r"forecast_Taipei_5d_both_desktop\.png", html)
    assert "<source" not in html


def test_variant_auto_renders_both_and_uses_picture_source(env):
    html = text_of(env["client"].get("/?variant=auto"))
    assert 'media="(max-width: 767px)"' in html
    assert re.search(r"forecast_Taipei_5d_both_desktop\.png", html)
    assert re.search(r"forecast_Taipei_5d_both_mobile\.png", html)


def test_prune_static_keeps_only_latest_files(env):
    static = env["static"]
    for index in range(5):
        path = static / f"forecast_Demo_{index}d_max_desktop.png"
        path.write_bytes(b"x")
        os.utime(path, (1_700_000_000 + index, 1_700_000_000 + index))
    app_module.prune_static(limit=2)
    remaining = sorted(path.name for path in static.glob("forecast_*.png"))
    assert len(remaining) == 2
    assert "forecast_Demo_4d_max_desktop.png" in remaining


def test_image_filename_is_sanitised():
    name = app_module.image_filename(("Taipei",), 7, "both", "mobile")
    assert name == "forecast_Taipei_7d_both_mobile.png"
    assert re.match(r"^forecast_[A-Za-z0-9_-]+\.png$", name)


def test_concurrent_requests_do_not_cross_image_paths(env):
    results: list[tuple] = []

    def hit(params):
        client = app_module.app.test_client()
        response = client.get("/", query_string=params)
        results.append(
            (params, response.status_code, re.findall(r"forecast_[A-Za-z0-9_-]+\.png", text_of(response)))
        )

    threads = []
    for _ in range(4):
        threads.append(threading.Thread(target=hit, args=({"city": "Taipei", "days": "3"},)))
        threads.append(
            threading.Thread(target=hit, args=({"city": "Kaohsiung", "days": "7"},))
        )
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(results) == 8
    for params, status, names in results:
        assert status == 200
        assert params["city"] in names[0]
        assert f"_{params['days']}d_" in names[0]
    assert len({name for _, _, names in results for name in names}) == 4  # 每組 2 個 variant


def test_concurrent_cold_load_only_fetches_once(env):
    statuses: list[int] = []

    def hit():
        client = app_module.app.test_client()
        statuses.append(client.get("/", query_string={"city": "Taipei", "days": "6"}).status_code)

    threads = [threading.Thread(target=hit) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert statuses == [200] * 6
    assert len(env["calls"]) == 1


def test_parse_query_edge_cases():
    parse = app_module.parse_query

    assert parse(MultiDict([("days", "3.5")])).days == 5
    assert parse(MultiDict([("days", "abc")])).days == 5
    assert parse(MultiDict([("days", "0")])).days == 1
    assert parse(MultiDict([("days", "99")])).days == 7
    assert parse(MultiDict([("days", "-3")])).days == 5
    # 只接受 ASCII 整數
    assert parse(MultiDict([("days", "1_0")])).days == 5
    assert parse(MultiDict([("days", "１")])).days == 5
    assert parse(MultiDict([("days", "٣")])).days == 5
    assert parse(MultiDict([("days", " 4 ")])).days == 4
    assert parse(MultiDict([("city", "Nowhere")])).cities == ("Taipei",)
    assert parse(MultiDict([("city", "Taipei"), ("city", "Taipei")])).cities == ("Taipei",)
    assert parse(MultiDict([("city", "")])).cities == ("Taipei",)

    capped = parse(
        MultiDict(
            [("city", "Taipei"), ("city", "Kaohsiung"), ("city", "Taichung"), ("city", "Tainan")]
        )
    )
    assert capped.cities == ("Taipei", "Taichung", "Kaohsiung")
    assert capped.mode == "max"

    defaults = parse(MultiDict([("mode", "weird"), ("variant", "weird"), ("refresh", "1")]))
    assert defaults.mode == "both"
    assert defaults.variant == "auto"
    assert defaults.refresh is True
