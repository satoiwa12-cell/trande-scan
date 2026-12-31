import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_scanner_json as b


def test_squeeze_missing_is_object() -> None:
    sq = b.calc_squeeze([100.0] * 10, [99.0] * 10, [100.0] * 10)
    assert sq == {"range_ratio_20d": None, "is_squeezed": False}


def test_carried_forward_preserves_price_and_flags() -> None:
    prev_items = {
        "1540": {
            "ticker": "1540",
            "observed_at": "2026-12-29",
            "price": 13850.0,
            "rs": {"r5d": 1.0, "r20d": 2.0, "r60d": 3.0, "vs_bench_20d": 0.5},
            "mtf_stage": {"stage": "STAGE_2_UP", "reason": "price>SMA20>SMA60"},
            "volatility_squeeze": {"range_ratio_20d": 0.68, "is_squeezed": True},
            "ma_zscore": -0.4,
            "flags": [],
            "spark_close_20d": [13800.0, 13850.0],
        }
    }
    payload = b.build_payload(
        scope="etf_core",
        as_of_date="2026-12-31",
        series_map={"1306": None, "1540": None},
        prev_items=prev_items,
        warnings=["fetch_failed:1540:http_429"],
    )
    row = next(x for x in payload["items"] if x["ticker"] == "1540")
    assert row["price"] == 13850.0
    assert "fetch_error" in row["flags"] and "carried_forward" in row["flags"]
    assert payload["meta"]["regime"] is None


if __name__ == "__main__":
    test_squeeze_missing_is_object()
    test_carried_forward_preserves_price_and_flags()
    print("OK")

