"""Local read-only Kiwoom cross-venue validation. Does not save or publish market data."""
import argparse
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from kiwoom_rest import KiwoomClient, KiwoomError, KST

def choose_credentials():
    app, secret = os.environ.get("KIWOOM_APP_KEY"), os.environ.get("KIWOOM_APP_SECRET")
    if app and secret:
        return app.strip(), secret.strip()
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
    except Exception:
        raise KiwoomError("No file dialog available. Use the previous PowerShell key-file selector.") from None
    try:
        ap = filedialog.askopenfilename(parent=root, title="Select App Key TXT",
                                        filetypes=[("Text files", "*.txt")])
        if not ap:
            raise KiwoomError("App Key selection cancelled")
        sp = filedialog.askopenfilename(parent=root, title="Select App Secret TXT",
                                        filetypes=[("Text files", "*.txt")])
        if not sp:
            raise KiwoomError("App Secret selection cancelled")
        if ap == sp:
            raise KiwoomError("Select two different credential files")
        try:
            return tuple(Path(p).read_text(encoding="utf-8-sig").strip() for p in (ap, sp))
        except (OSError, UnicodeError):
            raise KiwoomError("Could not read credential TXT files") from None
    finally:
        root.destroy()

def compare(client, codes, day):
    failures = 0
    print("Date:", day)
    print("Code     Venue    Close(KRW)        Volume    Turnover(100M KRW)")
    for code in codes:
        result = {}
        for venue in ("KRX", "NXT", "SOR"):
            try:
                row = client.daily(code, venue, day, days=1, adjusted=False)[0]
                if row[4] != day.isoformat():
                    raise KiwoomError(f"Requested date absent; latest returned {row[4]}")
                result[venue] = row
                print(f"{code:<8} {venue:<5} {row[8]:>13,} {row[9]:>13,} {row[10]/1e8:>20,.2f}")
            except KiwoomError as exc:
                failures += 1
                print(f"{code:<8} {venue:<5} unavailable: {exc}")
        if len(result) == 3:
            krx, nxt, sor = (result[v] for v in ("KRX", "NXT", "SOR"))
            print(f"  SOR minus KRX+NXT: volume {sor[9]-krx[9]-nxt[9]:+,} shares; "
                  f"turnover {(sor[10]-krx[10]-nxt[10])/1e8:+,.2f} (100M KRW)")
        print()
    print("Turnover is reported in million KRW; small rounding differences may occur.")
    print(f"Missing/error queries: {failures}. No site or repository data changed.")
    return 1 if failures else 0

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date", default=(datetime.now(KST).date()-timedelta(days=1)).isoformat())
    p.add_argument("--codes", nargs="+", default=["005930", "000660", "034020"])
    args = p.parse_args()
    try:
        day = date.fromisoformat(args.date)
        if day >= datetime.now(KST).date():
            p.error("Use a past date to avoid an incomplete session")
        client = KiwoomClient(*choose_credentials(), mode="live")
        client.authenticate()
        print("Kiwoom authentication OK (token not printed)")
        return compare(client, args.codes, day)
    except (KiwoomError, ValueError) as exc:
        print("Comparison failed:", exc)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
