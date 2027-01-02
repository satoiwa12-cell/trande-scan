
import json
import os
import time
from datetime import datetime, timedelta, timezone
import requests

API_KEY = os.environ.get("JQUANTS_API_KEY", "").strip()
if not API_KEY:
    raise RuntimeError("JQUANTS_API_KEY is empty")

HEADERS = {"x-api-key": API_KEY}
BASE = "https://api.jquants.com"

# 12週間ラグの外側（約1年前〜数週間前を避けた基準窓）
anchor_end = datetime.now(timezone.utc).date() - timedelta(days=365)
anchor_start = anchor_end - timedelta(days=14)
FROM_DATE = os.environ.get("JQUANTS_TEST_FROM") or anchor_start.isoformat()
TO_DATE = os.environ.get("JQUANTS_TEST_TO") or anchor_end.isoformat()

CHECKS = [
    ("master_single", f"{BASE}/v2/equities/master", {"code": "72030"}),
    ("calendar_all", f"{BASE}/v2/markets/calendar", {}),
    ("bars_daily", f"{BASE}/v2/equities/bars/daily", {"code": "72030", "from": FROM_DATE, "to": TO_DATE}),
    ("bars_etf_1306", f"{BASE}/v2/equities/bars/daily", {"code": "13060", "from": FROM_DATE, "to": TO_DATE}),
    ("topix_v2", f"{BASE}/v2/indices/bars/daily/topix", {"from": FROM_DATE, "to": TO_DATE}),
]

results = []
for i, (name, url, params) in enumerate(CHECKS):
    row = {"name": name, "endpoint": url.replace(BASE, ""), "status": None, "ok": False}
    try:
        r = requests.get(url, headers=HEADERS, params=params, timeout=20)
        row["status"] = r.status_code
        row["ok"] = r.status_code == 200
        try:
            data = r.json()
            if isinstance(data, dict):
                row["keys"] = list(data.keys())[:8]
                for k in ("data", "daily_quotes", "info", "topix"):
                    if isinstance(data.get(k), list):
                        row["row_count"] = len(data[k])
                        break
        except ValueError:
            row["body_preview"] = r.text[:200].replace("\n", " ")
        if not row["ok"] and "body_preview" not in row:
            row["body_preview"] = r.text[:200].replace("\n", " ")
    except Exception as e:
        row["body_preview"] = f"{type(e).__name__}: {e}"
    results.append(row)
    print(json.dumps(row, ensure_ascii=False))
    if i < len(CHECKS) - 1:
        time.sleep(13)

payload = {
    "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    "window": {"from": FROM_DATE, "to": TO_DATE},
    "results": results,
}
with open("jquants_smoke_result.json", "w", encoding="utf-8") as f:
    json.dump(payload, f, ensure_ascii=False, indent=2)
