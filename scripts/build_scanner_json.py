
from __future__ import annotations

import argparse
import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
BENCHMARK = "1306"
SCHEMA_VERSION = "1.0.0"
MODE = "trend_scanner_alert_only"
STAGES = {"STAGE_2_UP", "STAGE_1_3_BASE", "STAGE_4_DOWN", "UNKNOWN"}

ETF_CORE = [
    ("1306", "1306.T", "TOPIX連動型上場投信", "etf_core", "benchmark_equity"),
    ("1489", "1489.T", "NEXT FUNDS 日経平均高配当株50", "etf_core", "defensive"),
    ("1540", "1540.T", "純金上場信託", "etf_core", "hedge_commodity"),
    ("1615", "1615.T", "TOPIX銀行業上場投信", "etf_core", "sector_cycle"),
    ("2243", "2243.T", "GX 日経平均半導体 ETF", "etf_core", "theme_tech"),
    ("200A", "200A.T", "銘柄200A（ETF）", "etf_core", "single_slot_etf"),
    ("2644", "2644.T", "GX グローバル・リーダーズ ETF", "etf_core", "commodity_food"),
    ("1570", "1570.T", "NEXT FUNDS 日経平均レバレッジ・インデックス連動型上場投信", "etf_core", "leverage_bull"),
    ("1357", "1357.T", "NEXT FUNDS 日経平均ダブルインバース・インデックス連動型上場投信", "etf_core", "inverse_hedge"),
]

EQUITY_WATCH = [
    ("7203", "7203.T", "トヨタ自動車", "equity_watch", "swing_auto"),
    ("6758", "6758.T", "ソニーグループ", "equity_watch", "swing_tech"),
    ("8035", "8035.T", "東京エレクトロン", "equity_watch", "momentum_semi"),
]


def uniq_flags(flags: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for f in flags:
        s = str(f).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def fetch_yahoo_daily(symbol: str, range_str: str = "6mo") -> dict:
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/"
        f"{urllib.parse.quote(symbol)}?range={urllib.parse.quote(range_str)}&interval=1d"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    results = (data.get("chart") or {}).get("result") or []
    if not results:
        raise ValueError("invalid_chart_payload")
    res = results[0]
    ts_list = res.get("timestamp") or []
    quote = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    adj_list = None
    adj_wrap = ((res.get("indicators") or {}).get("adjclose") or [])
    if adj_wrap and isinstance(adj_wrap[0], dict):
        adj_list = adj_wrap[0].get("adjclose")

    closes, highs, lows = [], [], []
    last_date = ""
    for i, ts in enumerate(ts_list):
        raw_c = adj_list[i] if adj_list and i < len(adj_list) else (quote.get("close") or [None])[i]
        raw_h = (quote.get("high") or [None])[i]
        raw_l = (quote.get("low") or [None])[i]
        if raw_c is None or not math.isfinite(float(raw_c)):
            continue
        c = float(raw_c)
        h = float(raw_h) if raw_h is not None and math.isfinite(float(raw_h)) else c
        l = float(raw_l) if raw_l is not None and math.isfinite(float(raw_l)) else c
        closes.append(c)
        highs.append(h)
        lows.append(l)
        last_date = datetime.fromtimestamp(ts, tz=JST).strftime("%Y-%m-%d")

    if not closes:
        raise ValueError("empty_closes")
    return {"closes": closes, "highs": highs, "lows": lows, "last_date": last_date}


def calc_return(closes: list[float], lookback: int) -> float | None:
    if len(closes) <= lookback:
        return None
    last, prev = closes[-1], closes[-1 - lookback]
    if prev == 0:
        return None
    return round((last / prev - 1.0) * 100.0, 2)


def calc_sma(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def calc_mtf_stage(closes: list[float]) -> dict:
    if len(closes) < 60:
        return {"stage": "UNKNOWN", "reason": "insufficient_history"}
    ma20 = calc_sma(closes, 20)
    ma60 = calc_sma(closes, 60)
    if ma20 is None or ma60 is None:
        return {"stage": "UNKNOWN", "reason": "ma_null"}
    last = closes[-1]
    if last > ma20 and ma20 > ma60:
        return {"stage": "STAGE_2_UP", "reason": "price>SMA20>SMA60"}
    if last < ma20 and ma20 < ma60:
        return {"stage": "STAGE_4_DOWN", "reason": "price<SMA20<SMA60"}
    return {"stage": "STAGE_1_3_BASE", "reason": "mixed_ma"}


def calc_squeeze(highs: list[float], lows: list[float], closes: list[float]) -> dict:
    empty = {"range_ratio_20d": None, "is_squeezed": False}
    n = min(len(highs), len(lows), len(closes))
    if n < 25:
        return empty
    start = max(0, n - 20)
    ranges = [(highs[i] - lows[i]) / closes[i] for i in range(start, n) if closes[i] > 0]
    if len(ranges) < 10:
        return empty
    avg_r = sum(ranges) / len(ranges)
    if avg_r <= 0:
        return empty
    ratio = round(ranges[-1] / avg_r, 2)
    return {"range_ratio_20d": ratio, "is_squeezed": ratio <= 0.7}


def calc_ma_zscore(closes: list[float], ma_period: int = 20, lookback: int = 60) -> float | None:
    if len(closes) < ma_period + 5:
        return None
    diffs = []
    for i in range(ma_period - 1, len(closes)):
        ma = sum(closes[i - ma_period + 1 : i + 1]) / ma_period
        if ma > 0:
            diffs.append((closes[i] - ma) / ma)
    win = diffs[-lookback:]
    if len(win) < 25:
        return None
    mean = sum(win) / len(win)
    var = sum((x - mean) ** 2 for x in win) / len(win)
    std = math.sqrt(var)
    if std == 0 or not math.isfinite(std):
        return None
    return round((win[-1] - mean) / std, 2)


def calc_stale_days(obs_str: str, as_of_str: str) -> int | None:
    if not obs_str or not as_of_str:
        return None
    obs = datetime.strptime(obs_str, "%Y-%m-%d").replace(tzinfo=JST)
    as_of = datetime.strptime(as_of_str, "%Y-%m-%d").replace(tzinfo=JST)
    return max(0, round((as_of - obs).total_seconds() / 86400))


def load_prev_items(prev_path: str | None) -> dict[str, dict]:
    if not prev_path:
        return {}
    p = Path(prev_path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        items = data.get("items") if isinstance(data, dict) else []
        out: dict[str, dict] = {}
        for it in items or []:
            t = str((it or {}).get("ticker") or "").strip()
            if t and isinstance((it or {}).get("price"), (int, float)) and math.isfinite(float(it["price"])):
                out[t] = it
        return out
    except Exception:
        return {}


def build_payload(
    *,
    scope: str,
    as_of_date: str,
    series_map: dict[str, dict | None],
    prev_items: dict[str, dict],
    warnings: list[str],
) -> dict:
    universe = ETF_CORE + EQUITY_WATCH
    targets = universe if scope == "ALL" else [u for u in universe if u[3] == scope]

    bench = series_map.get(BENCHMARK)
    bench_closes = bench["closes"] if bench else []
    bench_sq = calc_squeeze(bench["highs"], bench["lows"], bench_closes) if bench else None
    bench_ret20 = calc_return(bench_closes, 20)

    regime = None
    if len(bench_closes) >= 60:
        stage = calc_mtf_stage(bench_closes)["stage"]
        ratio = bench_sq["range_ratio_20d"] if bench_sq else None
        if ratio is not None and ratio >= 1.5:
            regime = "HighVol_Stress"
        elif stage == "STAGE_2_UP":
            regime = "Trend_Calm"
        else:
            regime = "Range_Chop"
    else:
        warnings.append("benchmark_fetch_failed")

    macro_ratios = []
    gold = series_map.get("1540")
    if gold and bench and gold["closes"] and bench_closes and bench_closes[-1] > 0:
        macro_ratios.append({
            "pair": "GOLD_1540/TOPIX_1306",
            "value": round(gold["closes"][-1] / bench_closes[-1], 4),
        })

    items = []
    for ticker, _, name, u_scope, role in targets:
        s = series_map.get(ticker)
        if not s:
            prev = prev_items.get(ticker)
            if prev:
                obs = str(prev.get("observed_at") or "")
                stale_days = calc_stale_days(obs, as_of_date)
                sq_raw = prev.get("volatility_squeeze") or {}
                stage_raw = str(((prev.get("mtf_stage") or {}).get("stage")) or "UNKNOWN")
                stage = stage_raw if stage_raw in STAGES else "UNKNOWN"
                items.append({
                    "ticker": ticker,
                    "name": name,
                    "scope": u_scope,
                    "role": role,
                    "observed_at": obs,
                    "stale_days": stale_days,
                    "price": prev.get("price"),
                    "rs": prev.get("rs") or {"r5d": None, "r20d": None, "r60d": None, "vs_bench_20d": None},
                    "mtf_stage": {"stage": stage, "reason": "carried_forward"},
                    "volatility_squeeze": {
                        "range_ratio_20d": sq_raw.get("range_ratio_20d"),
                        "is_squeezed": bool(sq_raw.get("is_squeezed")),
                    },
                    "ma_zscore": prev.get("ma_zscore"),
                    "breakout": None,
                    "flags": uniq_flags(list(prev.get("flags") or []) + ["fetch_error", "carried_forward"]),
                    "spark_close_20d": list(prev.get("spark_close_20d") or [])[-20:],
                })
            else:
                items.append({
                    "ticker": ticker, "name": name, "scope": u_scope, "role": role,
                    "observed_at": "", "stale_days": None, "price": None,
                    "rs": {"r5d": None, "r20d": None, "r60d": None, "vs_bench_20d": None},
                    "mtf_stage": {"stage": "UNKNOWN", "reason": "fetch_error"},
                    "volatility_squeeze": {"range_ratio_20d": None, "is_squeezed": False},
                    "ma_zscore": None, "breakout": None, "flags": ["fetch_error"],
                    "spark_close_20d": [],
                })
            continue

        closes = s["closes"]
        ret20 = calc_return(closes, 20)
        vs_bench = round(ret20 - bench_ret20, 2) if (ret20 is not None and bench_ret20 is not None) else None
        stale_days = calc_stale_days(s["last_date"], as_of_date)
        flags = ["stale_data"] if (stale_days is not None and stale_days >= 2) else []

        items.append({
            "ticker": ticker,
            "name": name,
            "scope": u_scope,
            "role": role,
            "observed_at": s["last_date"],
            "stale_days": stale_days,
            "price": closes[-1],
            "rs": {
                "r5d": calc_return(closes, 5),
                "r20d": ret20,
                "r60d": calc_return(closes, 60),
                "vs_bench_20d": vs_bench,
            },
            "mtf_stage": calc_mtf_stage(closes),
            "volatility_squeeze": calc_squeeze(s["highs"], s["lows"], closes),
            "ma_zscore": calc_ma_zscore(closes, 20, 60),
            "breakout": None,
            "flags": uniq_flags(flags),
            "spark_close_20d": closes[-20:],
        })

    if not items:
        raise RuntimeError("validation_failed: items is empty")

    return {
        "schema_version": SCHEMA_VERSION,
        "mode": MODE,
        "meta": {
            "as_of_date": as_of_date,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source": "github_actions_yahoo_finance",
            "sources": {"primary_history": "yahoo_finance", "jquants_tier": "free_12w_supplement", "macro": "fred"},
            "regime": regime,
            "benchmark": BENCHMARK,
            "macro_ratios": macro_ratios,
            "warnings": uniq_flags(warnings),
        },
        "items": items,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scope", default="ALL")
    parser.add_argument("--prev", default="docs/data/scanner_state.json")
    parser.add_argument("--out", default="docs/data/scanner_state.json")
    args = parser.parse_args()

    scope = args.scope if args.scope in ("etf_core", "equity_watch", "ALL") else "ALL"
    universe = ETF_CORE + EQUITY_WATCH
    targets = universe if scope == "ALL" else [u for u in universe if u[3] == scope]
    fetch_list = targets if any(u[0] == BENCHMARK for u in targets) else [ETF_CORE[0]] + targets

    warnings: list[str] = []
    series_map: dict[str, dict | None] = {}
    for ticker, yf_sym, *_ in fetch_list:
        if ticker in series_map:
            continue
        try:
            series_map[ticker] = fetch_yahoo_daily(yf_sym, "6mo")
        except Exception as exc:
            series_map[ticker] = None
            warnings.append(f"fetch_failed:{ticker}:{exc}")

    as_of_date = datetime.now(JST).strftime("%Y-%m-%d")
    prev_items = load_prev_items(args.prev)
    payload = build_payload(
        scope=scope,
        as_of_date=as_of_date,
        series_map=series_map,
        prev_items=prev_items,
        warnings=warnings,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
