"""JEPXスポット市場の取引結果を取得し、ダッシュボード用のJSONを作る。

出典: 一般社団法人日本卸電力取引所（JEPX） https://www.jepx.jp/
サイトに負担をかけないよう、通常は当年度（と必要なら前年度）だけを取得する。
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://www.jepx.jp"
REFERER = f"{BASE}/electricpower/market-data/spot/"
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
OUT_DIR = ROOT / "docs" / "data"
JST = dt.timezone(dt.timedelta(hours=9))
UA = "jepx-dashboard (personal, daily)"

AREAS = ["北海道", "東北", "東京", "中部", "北陸", "関西", "中国", "四国", "九州"]
RECENT_DAYS = 60  # 30分値を持つ日数


def _get(url: str, data: bytes | None = None) -> bytes:
    req = urllib.request.Request(url, data=data, headers={"Referer": REFERER, "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def available_years() -> tuple[int, int]:
    body = _get(f"{BASE}/js/get_graph_year.php?dir=spot_summary").decode().strip()
    latest, oldest = (int(x) for x in body.split(","))
    return oldest, latest


def download_year(year: int) -> Path:
    form = urllib.parse.urlencode({"dir": "spot_summary", "file": f"spot_summary_{year}.csv"}).encode()
    raw = _get(f"{BASE}/_download.php", data=form)
    text = raw.decode("cp932")
    if not text.startswith("受渡日"):
        raise RuntimeError(f"{year}年度のCSVの形式が想定と違います")
    path = RAW_DIR / f"spot_summary_{year}.csv"
    path.write_text(text, encoding="utf-8", newline="")
    return path


NF_REFERER = f"{BASE}/nonfossil/market-data/"


def nf_available_years() -> tuple[int, int]:
    req = urllib.request.Request(f"{BASE}/js/get_graph_year.php?dir=nf_summary", headers={"Referer": NF_REFERER, "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        latest, oldest = (int(x) for x in r.read().decode().strip().split(","))
    return oldest, latest


def download_nf_year(year: int) -> Path:
    """非化石価値取引市場の年度別の約定結果を取得する。"""
    form = urllib.parse.urlencode({"dir": "nf_summary", "file": f"nf_summary_{year}.csv"}).encode()
    req = urllib.request.Request(f"{BASE}/_download.php", data=form, headers={"Referer": NF_REFERER, "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        text = r.read().decode("cp932")
    if not text.startswith("年度,開催回,商品"):
        raise RuntimeError(f"非化石 {year}年度のCSVの形式が想定と違います")
    path = RAW_DIR / f"nf_summary_{year}.csv"
    path.write_text(text, encoding="utf-8", newline="")
    return path


def build_nf_json() -> None:
    def num(x):
        try:
            return float(x)
        except ValueError:
            return None
    rows = []
    for path in sorted(RAW_DIR.glob("nf_summary_*.csv")):
        for r in csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))):
            if not r.get("年度"):
                continue
            parts = r["約定日"].split("/")
            if len(parts) != 3 or not all(x.isdigit() for x in parts):
                continue  # 開催されなかった回など
            y, mth, d = (int(x) for x in parts)
            rows.append({
                "fy": int(r["年度"]), "round": r["開催回"], "product": r["商品"],
                "date": f"{y:04d}-{mth:02d}-{d:02d}",
                "volume": num(r["約定総量(kWh)"]), "price": num(r["約定価格(円/kWh)"]),
                "price_max": num(r["約定最高価格(円/kWh)"]), "price_min": num(r["約定最低価格(円/kWh)"]),
                "bidders": num(r["入札会員数"]), "winners": num(r["約定会員数"]),
                "sell": num(r["売り入札量(kWh)"]), "buy": num(r["買い入札量(kWh)"]),
            })
    rows.sort(key=lambda r: (r["date"], r["product"]))
    out = {"meta": {"source": "一般社団法人日本卸電力取引所（JEPX）非化石価値取引市場",
                    "updated_at": dt.datetime.now(JST).isoformat(timespec="minutes")}, "rows": rows}
    (OUT_DIR / "nonfossil.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def fiscal_year(d: dt.date) -> int:
    return d.year if d.month >= 4 else d.year - 1


def load_rows() -> list[dict]:
    rows = []
    for path in sorted(RAW_DIR.glob("spot_summary_*.csv")):
        reader = csv.reader(io.StringIO(path.read_text(encoding="utf-8")))
        header = next(reader)
        idx_sys = header.index("システムプライス(円/kWh)")
        idx_vol = header.index("約定総量(kWh)")
        idx_area = [header.index(f"エリアプライス{a}(円/kWh)") for a in AREAS]
        for line in reader:
            if not line or not line[0]:
                continue
            rows.append({
                "date": line[0].replace("/", "-"),
                "slot": int(line[1]),
                "volume": float(line[idx_vol] or 0),
                "system": float(line[idx_sys]),
                "areas": [float(line[i]) if line[i] else None for i in idx_area],
            })
    rows.sort(key=lambda r: (r["date"], r["slot"]))
    return rows


def build_json(rows: list[dict]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    by_date: dict[str, list[dict]] = {}
    for r in rows:
        by_date.setdefault(r["date"], []).append(r)
    dates = sorted(by_date)

    def avg(vals):
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    daily = []
    for d in dates:
        rs = by_date[d]
        daily.append({
            "date": d,
            "system": avg([r["system"] for r in rs]),
            "areas": [avg([r["areas"][i] for r in rs]) for i in range(len(AREAS))],
            "volume": round(sum(r["volume"] for r in rs)),
        })

    recent = []
    for d in dates[-RECENT_DAYS:]:
        for r in by_date[d]:
            recent.append([d, r["slot"], r["system"], *r["areas"]])

    meta = {
        "source": "一般社団法人日本卸電力取引所（JEPX）",
        "source_url": BASE + "/",
        "areas": AREAS,
        "latest_date": dates[-1],
        "updated_at": dt.datetime.now(JST).isoformat(timespec="minutes"),
    }
    (OUT_DIR / "daily.json").write_text(json.dumps({"meta": meta, "daily": daily}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (OUT_DIR / "recent.json").write_text(json.dumps({"meta": meta, "columns": ["date", "slot", "system", *AREAS], "rows": recent}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build_monthly_json(rows: list[dict], profile_months: int = 36) -> None:
    """月別平均と、月ごとの時間帯別（30分コマ）平均価格を作る。"""
    n = len(AREAS)
    acc: dict[str, dict] = {}
    prof: dict[str, dict[int, list]] = {}
    for r in rows:
        m = r["date"][:7]
        a = acc.setdefault(m, {"n": 0, "sys": 0.0, "max": None, "min": None, "area": [0.0] * n, "an": [0] * n, "vol": 0.0, "days": set()})
        a["n"] += 1
        a["sys"] += r["system"]
        a["max"] = r["system"] if a["max"] is None else max(a["max"], r["system"])
        a["min"] = r["system"] if a["min"] is None else min(a["min"], r["system"])
        a["vol"] += r["volume"]
        a["days"].add(r["date"])
        for i, v in enumerate(r["areas"]):
            if v is not None:
                a["area"][i] += v
                a["an"][i] += 1
        p = prof.setdefault(m, {}).setdefault(r["slot"], [0, 0.0] + [0.0] * n + [0] * n)
        p[0] += 1
        p[1] += r["system"]
        for i, v in enumerate(r["areas"]):
            if v is not None:
                p[2 + i] += v
                p[2 + n + i] += 1
    months = sorted(acc)
    monthly = [{
        "month": m,
        "system": round(acc[m]["sys"] / acc[m]["n"], 2),
        "system_max": acc[m]["max"],
        "system_min": acc[m]["min"],
        "areas": [round(acc[m]["area"][i] / acc[m]["an"][i], 2) if acc[m]["an"][i] else None for i in range(n)],
        "volume_gwh": round(acc[m]["vol"] / 1e6, 1),
        "days": len(acc[m]["days"]),
    } for m in months]
    profile = {}
    for m in months[-profile_months:]:
        rows_m = []
        for slot in range(1, 49):
            p = prof[m].get(slot)
            if not p:
                rows_m.append(None)
                continue
            rows_m.append([round(p[1] / p[0], 2)] + [round(p[2 + i] / p[2 + n + i], 2) if p[2 + n + i] else None for i in range(n)])
        profile[m] = rows_m
    out = {"meta": {"areas": AREAS, "updated_at": dt.datetime.now(JST).isoformat(timespec="minutes"),
                    "note": "volume_gwhは約定総量（GWh）。最新月は途中までの値。"},
           "monthly": monthly, "profile": profile}
    (OUT_DIR / "monthly.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build_tie_json(rows: list[dict]) -> None:
    """東北東京間連系線の混雑を、東北と東京のエリアプライスの分断から推定する。

    東京 > 東北 のコマは東北→東京向き（順方向）で連系線の空容量が足りず市場が分断したとみなす。
    """
    it, ik = AREAS.index("東北"), AREAS.index("東京")
    monthly: dict[str, dict] = {}
    daily: dict[str, list[int]] = {}
    for r in rows:
        a, b = r["areas"][it], r["areas"][ik]
        if a is None or b is None:
            continue
        m = monthly.setdefault(r["date"][:7], {"slots": 0, "fwd": 0, "rev": 0, "fwd_spread": 0.0})
        d = daily.setdefault(r["date"], [0, 0, 0])
        m["slots"] += 1
        d[0] += 1
        if b - a > 0.005:
            m["fwd"] += 1
            m["fwd_spread"] += b - a
            d[1] += 1
        elif a - b > 0.005:
            m["rev"] += 1
            d[2] += 1
    months = [
        {
            "month": k,
            "fwd_rate": round(v["fwd"] / v["slots"], 4),
            "rev_rate": round(v["rev"] / v["slots"], 4),
            "fwd_avg_spread": round(v["fwd_spread"] / v["fwd"], 2) if v["fwd"] else None,
        }
        for k, v in sorted(monthly.items())
    ]
    days = [{"date": k, "fwd_slots": v[1], "rev_slots": v[2], "slots": v[0]} for k, v in sorted(daily.items())[-400:]]
    out = {"meta": {"source": "一般社団法人日本卸電力取引所（JEPX）スポット市場のエリアプライスから推定",
                    "updated_at": dt.datetime.now(JST).isoformat(timespec="minutes")},
           "monthly": months, "daily": days}
    (OUT_DIR / "tohoku_tokyo.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--all", action="store_true", help="全年度を取得する（初回のみ）")
    args = p.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    oldest, latest = available_years()
    if args.all:
        years = list(range(oldest, latest + 1))
    else:
        today = dt.datetime.now(JST).date()
        years = {latest, fiscal_year(today)}
        if today.month == 4:  # 年度替わり直後は前年度の確定分も取り直す
            years.add(fiscal_year(today) - 1)
        years = sorted(y for y in years if oldest <= y <= latest)

    for i, y in enumerate(years):
        if i:
            time.sleep(3)
        print("download", download_year(y).name)
    # 非化石価値取引市場（年4回程度の開催なので、全年度でもファイルは小さい）
    nf_old, nf_latest = nf_available_years()
    nf_years = range(nf_old, nf_latest + 1) if args.all or not list(RAW_DIR.glob("nf_summary_*.csv")) else [nf_latest]
    for y in nf_years:
        time.sleep(3)
        print("download", download_nf_year(y).name)
    build_nf_json()

    rows = load_rows()
    build_json(rows)
    build_tie_json(rows)
    build_monthly_json(rows)
    print("built json")


if __name__ == "__main__":
    main()
