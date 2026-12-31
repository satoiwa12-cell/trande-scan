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
            "observed_at": "2026-12-30",
            "price": 17340.0,
            "rs": {"r5d": 0.2, "r20d": 0.32, "r60d": -12.51, "vs_bench_20d": -1.48},
            "mtf_stage": {"stage": "STAGE_4_DOWN", "reason": "price<SMA20<SMA60"},
            "volatility_squeeze": {"range_ratio_20d": 0.86, "is_squeezed": False},
            "ma_zscore": 0.02,
            "flags": [],
            "spark_close_20d": [17545.0, 17340.0],
        }
    }
    payload = b.build_payload(
        scope="etf_core",
        as_of_date="2026-12-31",
        series_map={"1306": None, "1540": None},
        prev_items=prev_items,
        warnings=["fetch_failed:1306:simulated", "fetch_failed:1540:simulated"],
    )
    row = next(x for x in payload["items"] if x["ticker"] == "1540")
    assert row["price"] == 17340.0
    assert "fetch_error" in row["flags"] and "carried_forward" in row["flags"]
    assert payload["meta"]["regime"] is None
    assert "benchmark_fetch_failed" in payload["meta"]["warnings"]


if __name__ == "__main__":
    test_squeeze_missing_is_object()
    test_carried_forward_preserves_price_and_flags()
    print("OK")
