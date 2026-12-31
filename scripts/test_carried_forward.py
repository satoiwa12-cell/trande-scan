from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_scanner_json as b


def main() -> None:
    prev_path = ROOT / "docs" / "data" / "scanner_state.json"
    prev_items = b.load_prev_items(str(prev_path))
    assert prev_items, "prev_items is empty; check docs/data/scanner_state.json"

    benchmark, universe_items = b.load_universe(str(ROOT / "config" / "universe.json"))
    series_a = {
        "1306": {
            "closes": [410.0 + i * 0.1 for i in range(70)],
            "highs": [411.0 + i * 0.1 for i in range(70)],
            "lows": [409.0 + i * 0.1 for i in range(70)],
            "last_date": "2026-12-30",
        },
        "1540": None,
    }
    payload_a = b.build_payload(
        scope="etf_core",
        benchmark=benchmark,
        universe_items=universe_items,
        extra_items=[],
        as_of_date="2026-12-31",
        series_map=series_a,
        prev_items=prev_items,
        warnings=["fetch_failed:1540:simulated_429"],
    )
    row_1540 = next(x for x in payload_a["items"] if x["ticker"] == "1540")
    print("[Case A] warnings:", payload_a["meta"]["warnings"])
    print("[Case A] 1540 price:", row_1540["price"], "flags:", row_1540["flags"], "reason:", row_1540["mtf_stage"]["reason"])

    payload_b = b.build_payload(
        scope="etf_core",
        benchmark=benchmark,
        universe_items=universe_items,
        extra_items=[],
        as_of_date="2026-12-31",
        series_map={},
        prev_items=prev_items,
        warnings=["fetch_failed:ALL:network_error"],
    )
    row_1306 = next(x for x in payload_b["items"] if x["ticker"] == "1306")
    print("[Case B] regime:", payload_b["meta"]["regime"], "warnings:", payload_b["meta"]["warnings"])
    print("[Case B] 1306 price:", row_1306["price"], "flags:", row_1306["flags"])


if __name__ == "__main__":
    main()
