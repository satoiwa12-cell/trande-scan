import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_scanner_json as b


def test_squeeze_missing_is_object() -> None:
    sq = b.calc_squeeze([100.0] * 10, [99.0] * 10, [100.0] * 10)
    assert sq == {"range_ratio_20d": None, "is_squeezed": False}


def test_breakout_dual_flags() -> None:
    closes = [100.0] * 20 + [105.0]
    bo = b.calc_breakout(closes, True)
    assert bo == {"is_breakout_20d": True, "squeeze_breakout": True, "ref_high_20d": 100.0}


def test_new_ticker_failed_excluded_with_warning() -> None:
    universe = [{"ticker": "1306", "yf_symbol": "1306.T", "name": "TOPIX", "scope": "etf_core", "role": "benchmark_equity"}]
    extra = [{"ticker": "9999", "yf_symbol": "9999.T", "name": "追加銘柄 9999", "scope": "equity_watch", "role": "extra_watch"}]
    series = {"1306": {"closes": [100.0] * 70, "highs": [101.0] * 70, "lows": [99.0] * 70, "last_date": "2026-12-30"}, "9999": None}
    payload = b.build_payload(
        scope="ALL",
        benchmark="1306",
        universe_items=universe,
        extra_items=extra,
        as_of_date="2026-12-31",
        series_map=series,
        prev_items={},
        warnings=[],
    )
    assert all(x["ticker"] != "9999" for x in payload["items"])
    assert "new_ticker_fetch_failed:9999" in payload["meta"]["warnings"]


if __name__ == "__main__":
    test_squeeze_missing_is_object()
    test_breakout_dual_flags()
    test_new_ticker_failed_excluded_with_warning()
    print("OK")
