"""OCCTOの連系線潮流実績（東北-東京間）から、ダッシュボード用の混雑度データを作る。

順方向＝東北→東京。使用率＝潮流実績÷運用容量（順方向）。
出典: 電力広域的運営推進機関（OCCTO）系統情報サービス
"""
from __future__ import annotations

import csv
import datetime as dt
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "raw" / "occto_flow_tohoku_tokyo.csv"
OUT = ROOT / "docs" / "data" / "tie_flow.json"
JST = dt.timezone(dt.timedelta(hours=9))
RECENT_DAYS = 60
HIGH = 0.95  # これ以上を「ほぼ上限まで使用」とみなす


def num(s: str) -> float | None:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def slot_of(date: str, hhmm: str) -> tuple[str, int]:
    """5分値（終了時刻表記）を30分コマ（1〜48）に割り当てる。24:00は当日の最終コマ。"""
    h, m = (int(x) for x in hhmm.split(":"))
    minutes = h * 60 + m  # 区間の終わり
    return date, (minutes - 1) // 30 + 1


def summarize(recs: list[dict]) -> dict:
    util = [r["util"] for r in recs if r["util"] is not None]
    return {
        "util_avg": round(sum(util) / len(util), 4) if util else None,
        "util_max": round(max(util), 4) if util else None,
        "high_share": round(sum(1 for u in util if u >= HIGH) / len(util), 4) if util else None,
        "no_room_share": round(sum(1 for r in recs if r["room"] is not None and r["room"] <= 0) / len(recs), 4) if recs else None,
        "flow_avg": round(sum(r["flow"] for r in recs if r["flow"] is not None) / max(1, sum(1 for r in recs if r["flow"] is not None))),
        "cap_avg": round(sum(r["cap"] for r in recs if r["cap"] is not None) / max(1, sum(1 for r in recs if r["cap"] is not None))),
    }


def main() -> None:
    if not SRC.exists():
        print("OCCTOのデータがないので省略")
        return
    recs = []
    with SRC.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cap, flow = num(row["運用容量(順方向)"]), num(row["潮流実績"])
            recs.append({
                "date": row["対象日付"].replace("/", "-"),
                "time": row["対象時刻"],
                "cap": cap,
                "flow": flow,
                "room": num(row["空容量(順方向)"]),
                "util": flow / cap if cap and flow is not None and cap > 0 else None,
            })
    by_day, by_month, by_slot = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in recs:
        by_day[r["date"]].append(r)
        by_month[r["date"][:7]].append(r)
        by_slot[slot_of(r["date"], r["time"])].append(r)

    days = sorted(by_day)
    recent_days = set(days[-RECENT_DAYS:])
    slots = []
    for (d, s), rs in sorted(by_slot.items()):
        if d not in recent_days:
            continue
        sm = summarize(rs)
        slots.append([d, s, sm["cap_avg"], sm["flow_avg"], sm["util_avg"]])

    out = {
        "meta": {
            "source": "電力広域的運営推進機関（OCCTO）系統情報サービス 連系線潮流実績",
            "line": "東北-東京間（相馬双葉幹線）",
            "direction": "順方向（東北→東京）",
            "high_threshold": HIGH,
            "latest_date": days[-1],
            "updated_at": dt.datetime.now(JST).isoformat(timespec="minutes"),
        },
        "monthly": [{"month": m, **summarize(by_month[m])} for m in sorted(by_month)],
        "daily": [{"date": d, **summarize(by_day[d])} for d in days],
        "slot_columns": ["date", "slot", "cap", "flow", "util"],
        "slots": slots,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("built", OUT.name, len(days), "days")


if __name__ == "__main__":
    main()
