from __future__ import annotations

import argparse
import json
import math
import os
import re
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
TICKER_RE = re.compile(r"^[0-9A-Z]{4}$")

DEFAULT_UNIVERSE = [
    {"ticker": "1306", "yf_symbol": "1306.T", "name": "TOPIX連動型上場投信", "scope": "etf_core", "role": "benchmark_equity"},
    {"ticker": "1489", "yf_symbol": "1489.T", "name": "NEXT FUNDS 日経平均高配当株50", "scope": "etf_core", "role": "defensive"},
    {"ticker": "1540", "yf_symbol": "1540.T", "name": "純金上場信託", "scope": "etf_core", "role": "hedge_commodity"},
    {"ticker": "1615", "yf_symbol": "1615.T", "name": "TOPIX銀行業上場投信", "scope": "etf_core", "role": "sector_cycle"},
    {"ticker": "2243", "yf_symbol": "2243.T", "name": "GX 日経平均半導体 ETF", "scope": "etf_core", "role": "theme_tech"},
    {"ticker": "200A", "yf_symbol": "200A.T", "name": "銘柄200A（ETF）", "scope": "etf_core", "role": "single_slot_etf"},
    {"ticker": "2644", "yf_symbol": "2644.T", "name": "GX グローバル・リーダーズ ETF", "scope": "etf_core", "role": "commodity_food"},
    {"ticker": "1570", "yf_symbol": "1570.T", "name": "NEXT FUNDS 日経平均レバレッジ・インデックス連動型上場投信", "scope": "etf_core", "role": "leverage_bull"},
    {"ticker": "1357", "yf_symbol": "1357.T", "name": "NEXT FUNDS 日経平均ダブルインバース・インデックス連動型上場投信", "scope": "etf_core", "role": "inverse_hedge"},
    {"ticker": "7203", "yf_symbol": "7203.T", "name": "トヨタ自動車", "scope": "equity_watch", "role": "swing_auto"},
    {"ticker": "6758", "yf_symbol": "6758.T", "name": "ソニーグループ", "scope": "equity_watch", "role": "swing_tech"},
    {"ticker": "8035", "yf_symbol": "8035.T", "name": "東京エレクトロン", "scope": "equity_watch", "role": "momentum_semi"},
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


def parse_ticker_list(raw: str) -> tuple[list[str], list[str]]:
    if not raw or not raw.strip():
        return [], []
    tokens = re.split(r"[\s,、;]+", raw.strip())
    tickers: list[str] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        t = tok.upper().replace(".T", "").strip()
        if not t:
            continue
        if not TICKER_RE.match(t):
            warnings.append(f"invalid_ticker:{tok}")
            continue
        if t in seen:
            continue
        seen.add(t)
        tickers.append(t)
    return tickers, warnings


def parse_extra_tickers(raw: str, default_scope: str) -> tuple[list[dict], list[str]]:
    tickers, warnings = parse_ticker_list(raw)
    scope = default_scope if default_scope in ("etf_core", "equity_watch") else "equity_watch"
    added = [
        {
            "ticker": t,
            "yf_symbol": f"{t}.T",
            "name": f"追加銘柄 {t}",
            "scope": scope,
            "role": "extra_watch",
        }
        for t in tickers
    ]
    return added, warnings


def load_universe(path_str: str | None) -> tuple[str, list[dict]]:
    if not path_str:
        return BENCHMARK, [dict(x) for x in DEFAULT_UNIVERSE]
    p = Path(path_str)
    if not p.exists():
        return BENCHMARK, [dict(x) for x in DEFAULT_UNIVERSE]
    data = json.loads(p.read_text(encoding="utf-8"))
    bench = str((data or {}).get("benchmark") or BENCHMARK).strip() or BENCHMARK
    raw_items = (data or {}).get("items") or []
    items: list[dict] = []
    for row in raw_items:
        t = str((row or {}).get("ticker") or "").strip().upper()
        if not t:
            continue
        scope = row.get("scope") if row.get("scope") in ("etf_core", "equity_watch") else "etf_core"
        items.append({
            "ticker": t,
            "yf_symbol": str(row.get("yf_symbol") or f"{t}.T").strip(),
            "name": str(row.get("name") or t).strip(),
            "scope": scope,
            "role": str(row.get("role") or "sector_cycle").strip(),
        })
    return bench, items or [dict(x) for x in DEFAULT_UNIVERSE]


def save_universe(path_str: str, benchmark: str, items: list[dict]) -> None:
    p = Path(path_str)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {"benchmark": benchmark, "items": items}
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fetch_jquants_master_names(api_key: str, warnings: list[str]) -> dict[str, str]:
    key = (api_key or "").strip()
    if not key:
        return {}
    url = "https://api.jquants.com/v2/equities/master"
    req = urllib.request.Request(
        url,
        headers={
            "x-api-key": key,
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        warnings.append(f"jquants_master_failed:{exc}")
        return {}

    rows = data.get("data") or data.get("info") or []
    names: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("Code") or row.get("code") or "").strip().upper()
        if len(code) == 5 and code.endswith("0"):
            code = code[:4]
        name = str(
            row.get("CoName")
            or row.get("CompanyName")
            or row.get("name")
            or ""
        ).strip()
        if code and name:
            names[code] = name
    return names


def resolve_item_names(
    items: list[dict],
    prev_items: dict[str, dict],
    api_key: str,
    warnings: list[str],
) -> list[dict]:
    unresolved = [
        it for it in items
        if it.get("role") == "extra_watch" or str(it.get("name", "")).startswith("追加銘柄 ")
    ]
    jq_names = fetch_jquants_master_names(api_key, warnings) if unresolved else {}

    resolved: list[dict] = []
    for it in items:
        row = dict(it)
        ticker = row["ticker"]
        prev_name = str((prev_items.get(ticker) or {}).get("name") or "").strip()
        current_name = str(row.get("name") or "").strip()

        if current_name and not current_name.startswith("追加銘柄 "):
            resolved.append(row)
            continue
        if prev_name and not prev_name.startswith("追加銘柄 "):
            row["name"] = prev_name
        elif ticker in jq_names:
            row["name"] = jq_names[ticker]
        resolved.append(row)
    return resolved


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


def calc_breakout(closes: list[float], is_squeezed: bool) -> dict | None:
    if not isinstance(closes, list) or len(closes) < 21:
        return None
    ref_high = max(closes[-21:-1])
    if not math.isfinite(ref_high):
        return None
    last = closes[-1]
    is_bo = bool(last >= ref_high)
    return {
        "is_breakout_20d": is_bo,
        "squeeze_breakout": bool(is_bo and is_squeezed),
        "ref_high_20d": round(ref_high, 4),
    }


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
    benchmark: str,
    universe_items: list[dict],
    extra_items: list[dict],
    removed_tickers: set[str] | None = None,
    as_of_date: str,
    series_map: dict[str, dict | None],
    prev_items: dict[str, dict],
    warnings: list[str],
) -> dict:
    removed = {t for t in (removed_tickers or set()) if t != benchmark}
    merged_map: dict[str, dict] = {}
    for row in universe_items + extra_items:
        t = row["ticker"]
        if t in removed:
            continue
        if t not in merged_map:
            merged_map[t] = dict(row)
    merged_list = list(merged_map.values())
    extra_tickers = {x["ticker"] for x in extra_items if x["ticker"] not in removed}

    targets = merged_list if scope == "ALL" else [u for u in merged_list if u["scope"] == scope or u["ticker"] in extra_tickers]

    bench = series_map.get(benchmark)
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
    local_warnings = list(warnings)
    for u in targets:
        ticker = u["ticker"]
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
                    "name": u["name"],
                    "scope": u["scope"],
                    "role": u["role"],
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
                    "breakout": prev.get("breakout"),
                    "flags": uniq_flags(list(prev.get("flags") or []) + ["fetch_error", "carried_forward"]),
                    "spark_close_20d": list(prev.get("spark_close_20d") or [])[-20:],
                })
            else:
                local_warnings.append(f"new_ticker_fetch_failed:{ticker}")
            continue

        closes = s["closes"]
        ret20 = calc_return(closes, 20)
        vs_bench = round(ret20 - bench_ret20, 2) if (ret20 is not None and bench_ret20 is not None) else None
        stale_days = calc_stale_days(s["last_date"], as_of_date)
        flags = ["stale_data"] if (stale_days is not None and stale_days >= 2) else []
        sq = calc_squeeze(s["highs"], s["lows"], closes)
        bo = calc_breakout(closes, bool(sq["is_squeezed"]))

        items.append({
            "ticker": ticker,
            "name": u["name"],
            "scope": u["scope"],
            "role": u["role"],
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
            "volatility_squeeze": sq,
            "ma_zscore": calc_ma_zscore(closes, 20, 60),
            "breakout": bo,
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
            "benchmark": benchmark,
            "macro_ratios": macro_ratios,
            "warnings": uniq_flags(local_warnings),
        },
        "items": items,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scope", default="ALL")
    parser.add_argument("--universe", default="config/universe.json")
    parser.add_argument("--extra-tickers", default="")
    parser.add_argument("--remove-tickers", default="")
    parser.add_argument("--persist-universe", action="store_true")
    parser.add_argument("--prev", default="docs/data/scanner_state.json")
    parser.add_argument("--out", default="docs/data/scanner_state.json")
    args = parser.parse_args()

    scope = args.scope if args.scope in ("etf_core", "equity_watch", "ALL") else "ALL"
    benchmark, universe_items = load_universe(args.universe)
    extra_items, extra_warnings = parse_extra_tickers(args.extra_tickers, scope)
    removed_list, remove_warnings = parse_ticker_list(args.remove_tickers)
    removed_set = {t for t in removed_list if t != benchmark}

    warnings: list[str] = list(extra_warnings) + list(remove_warnings)
    if benchmark in removed_list:
        warnings.append(f"benchmark_protected:{benchmark}")

    prev_items = load_prev_items(args.prev)
    api_key = os.environ.get("JQUANTS_API_KEY", "")

    existing_tickers = {x["ticker"] for x in universe_items}
    new_to_persist = [x for x in extra_items if x["ticker"] not in existing_tickers and x["ticker"] not in removed_set]
    new_to_persist = resolve_item_names(new_to_persist, prev_items, api_key, warnings)

    updated_universe = [x for x in universe_items if x["ticker"] not in removed_set] + new_to_persist
    if args.persist_universe and (new_to_persist or removed_set):
        save_universe(args.universe, benchmark, updated_universe)

    extra_resolved = resolve_item_names(
        [x for x in extra_items if x["ticker"] not in removed_set],
        prev_items,
        api_key,
        warnings,
    )

    merged_map: dict[str, dict] = {}
    for row in updated_universe + extra_resolved:
        if row["ticker"] not in merged_map:
            merged_map[row["ticker"]] = row
    merged_items = list(merged_map.values())

    extra_ticker_set = {x["ticker"] for x in extra_resolved}
    targets = merged_items if scope == "ALL" else [u for u in merged_items if u["scope"] == scope or u["ticker"] in extra_ticker_set]
    fetch_list = targets if any(u["ticker"] == benchmark for u in targets) else [
        {"ticker": benchmark, "yf_symbol": f"{benchmark}.T", "name": benchmark, "scope": "etf_core", "role": "benchmark_equity"}
    ] + targets

    series_map: dict[str, dict | None] = {}
    for u in fetch_list:
        ticker = u["ticker"]
        if ticker in series_map:
            continue
        try:
            series_map[ticker] = fetch_yahoo_daily(u["yf_symbol"], "6mo")
        except Exception as exc:
            series_map[ticker] = None
            warnings.append(f"fetch_failed:{ticker}:{exc}")

    as_of_date = datetime.now(JST).strftime("%Y-%m-%d")
    payload = build_payload(
        scope=scope,
        benchmark=benchmark,
        universe_items=updated_universe,
        extra_items=extra_resolved,
        removed_tickers=removed_set,
        as_of_date=as_of_date,
        series_map=series_map,
        prev_items=prev_items,
        warnings=warnings,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
