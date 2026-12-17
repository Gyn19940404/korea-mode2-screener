"""Local-only data collector: no public uploads, no trading, no secret storage."""
import argparse
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from kiwoom_rest import KST, KiwoomClient, KiwoomError, local_credentials

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = """CREATE TABLE IF NOT EXISTS daily_chart (
 code TEXT NOT NULL, venue TEXT NOT NULL, regular_session INTEGER NOT NULL,
 adjusted INTEGER NOT NULL, trade_date TEXT NOT NULL, open_won INTEGER NOT NULL,
 high_won INTEGER NOT NULL, low_won INTEGER NOT NULL, close_won INTEGER NOT NULL,
 volume_shares INTEGER NOT NULL, turnover_won_million_precision INTEGER NOT NULL,
 observed_at TEXT NOT NULL,
 PRIMARY KEY(code,venue,regular_session,adjusted,trade_date))"""

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=["live", "mock"], default="live")
    p.add_argument("--venue", choices=["KRX", "NXT", "SOR"], default="KRX")
    p.add_argument("--date", default=(datetime.now(KST).date()-timedelta(days=1)).isoformat())
    p.add_argument("--days", type=int, default=20)
    p.add_argument("--regular", action="store_true")
    p.add_argument("--adjusted", action="store_true")
    p.add_argument("--codes", nargs="+", default=["005930", "000660", "034020"])
    p.add_argument("--all", action="store_true", help="Request the KOSPI/KOSDAQ stock lists and collect all codes")
    p.add_argument("--save", action="store_true", help="Save to ignored local SQLite DB (never pushed)")
    args = p.parse_args()
    if args.all and not args.save:
        p.error("--all requires --save")
    if args.mode == "mock" and args.venue != "KRX":
        p.error("mock mode supports KRX only")
    if not (1 <= args.days <= 1000):
        p.error("--days must be 1..1000")
    try:
        end = datetime.strptime(args.date, "%Y-%m-%d").date()
    except ValueError:
        p.error("date must be YYYY-MM-DD")
    if end >= datetime.now(KST).date():
        p.error("use a past date; same-day data may be incomplete")
    db = None
    try:
        client = KiwoomClient(*local_credentials(), mode=args.mode)
        client.authenticate()
        print("Kiwoom authentication OK (token not printed)")
        if args.all:
            codes = sorted(set(client.stock_list("KOSPI")) | set(client.stock_list("KOSDAQ")))
            if len(codes) < 2000:
                raise KiwoomError(f"Market list unexpectedly small: {len(codes)}")
        else:
            codes = list(dict.fromkeys(args.codes))
        if args.save:
            db_dir = ROOT / ".kiwoom-private"
            db_dir.mkdir(exist_ok=True)
            db = sqlite3.connect(db_dir / f"{args.mode}.sqlite3")
            db.execute(SCHEMA)
        failed = []
        ok = 0
        for code in codes:
            try:
                rows = client.daily(code, args.venue, end, args.days, args.regular, args.adjusted)
                if db:
                    stamp = datetime.now(KST).isoformat()
                    with db:
                        db.executemany("INSERT OR REPLACE INTO daily_chart VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                       [(*r, stamp) for r in rows])
                print(f"{code} {args.venue}: {len(rows)} sessions, {rows[0][4]}..{rows[-1][4]}")
                ok += 1
            except KiwoomError as exc:
                print(f"{code}: {exc}")
                failed.append(code)
        print(f"Completed: {ok}/{len(codes)}; failures: {len(failed)}. No website data changed.")
        return 1 if failed else 0
    except KiwoomError as exc:
        print(f"Kiwoom collection failed: {exc}")
        return 1
    finally:
        if db:
            db.close()

if __name__ == "__main__":
    raise SystemExit(main())
