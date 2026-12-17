"""On-demand Kiwoom quote snapshots. Market data only, no orders, no upload."""
from __future__ import annotations

import argparse
import csv
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from kiwoom_rest import KiwoomClient, KiwoomError, KST, ROUTES, SUFFIX, integer
from kiwoom_compare import choose_credentials

ROOT = Path(__file__).resolve().parents[1]
# Only the market-data watchlist read endpoint is enabled.
ROUTES["ka10095"] = ("/api/dostk/stkinfo", "atn_stk_infr")
FIELDS = ["collected_at_kst", "trade_date", "last_trade_time", "quote_time",
          "code", "name", "market", "requested_venue", "response_code",
          "price_won", "open_won", "high_won", "low_won", "change_pct",
          "volume_shares", "turnover_million_won", "market_cap_100m_won",
          "source_tr", "date_status", "target_slot_kst"]

def optional_int(data, key):
    if str(data.get(key, "")).strip() in ("", "-", "None"):
        return ""
    return integer(data[key], key)

def change(data):
    try:
        n = Decimal(str(data.get("flu_rt", "")).replace("%", "").replace(",", ""))
        return str(n) if n.is_finite() else ""
    except InvalidOperation:
        return ""

def parse_quote(data, requested, venue, observed, market=""):
    raw_code = str(data.get("stk_cd", "")).strip()
    code = raw_code.removesuffix("_AL").removesuffix("_NX")
    if code not in requested:
        raise KiwoomError("Unexpected stock code in response")
    if raw_code.endswith("_NX") and venue != "NXT" or raw_code.endswith("_AL") and venue != "SOR":
        raise KiwoomError("Unexpected venue suffix")
    try:
        trade_date = datetime.strptime(str(data.get("dt", "")), "%Y%m%d").date()
    except ValueError:
        raise KiwoomError("Missing or invalid source trade date") from None
    if trade_date > observed.date():
        raise KiwoomError("Future-dated quote")
    last = str(data.get("cntr_tm", "")).strip()
    bid = str(data.get("bid_tm", "")).strip()
    def time_value(s):
        try:
            return datetime.strptime(s, "%H%M%S").time().isoformat() if len(s) == 6 else ""
        except ValueError:
            return ""
    return dict(zip(FIELDS, [
        observed.isoformat(), trade_date.isoformat(), time_value(last), time_value(bid),
        code, str(data.get("stk_nm", "")).strip(), market, venue, raw_code,
        integer(data.get("cur_prc"), "cur_prc"),
        optional_int(data,"open_pric"), optional_int(data,"high_pric"), optional_int(data,"low_pric"),
        change(data), integer(data.get("trde_qty"),"trde_qty"),
        integer(data.get("trde_prica"),"trde_prica"), optional_int(data,"mac"),
        "ka10095", "same_day" if trade_date == observed.date() else "prior_session"]))

def fetch_batch(client, codes, venue, market_map):
    requested = set(codes)
    result = {}
    query = {"stk_cd": "|".join(c + SUFFIX[venue] for c in codes)}
    for page in client.pages("ka10095", query):
        observed = datetime.now(KST)
        for raw in page:
            row = parse_quote(raw, requested, venue, observed)
            if row["code"] in result:
                raise KiwoomError("Duplicate stock code in response")
            row["market"] = market_map.get(row["code"], "")
            result[row["code"]] = row
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--venue", choices=["KRX","NXT","SOR"], default="SOR")
    p.add_argument("--codes", nargs="+", default=["005930","000660","034020"])
    p.add_argument("--all", action="store_true")
    p.add_argument("--save", action="store_true")
    p.add_argument("--require-today", action="store_true", help="Fail when any quote has an earlier source trading date; useful for automatic captures")
    p.add_argument("--slot", choices=["manual","0930","1200","1430","2010"], default="manual")
    p.add_argument("--market-day-check", action="store_true", help="Check current trade date on liquid stocks before a full-market capture")
    p.add_argument("--batch-size", type=int, default=20)
    args=p.parse_args()
    if not 1 <= args.batch_size <= 20:
        p.error("Batch size must be 1..20 until the limit is validated.")
    if args.all and not args.save:
        p.error("--all requires --save")
    try:
        client=KiwoomClient(*choose_credentials(), mode="live")
        client.authenticate()
        print("Kiwoom authentication OK (token not printed)")
        market_map={}
        if args.market_day_check:
            probe=fetch_batch(client, ["005930","000660","034020"], args.venue, market_map)
            if not any(x["date_status"] == "same_day" for x in probe.values()):
                print("No current-session quotes in market-day probe. Holiday, stale data, or delayed opening; capture skipped.")
                return 2
        if args.all:
            for market in ("KOSPI","KOSDAQ"):
                stock_list=client.stock_list(market)
                print(market, "returned", len(stock_list), "codes")
                for code in stock_list:
                    if code in market_map:
                        raise KiwoomError("Market lists overlap")
                    market_map[code]=market
            codes=sorted(market_map)
            if len(codes)<2000:
                raise KiwoomError("Unexpectedly small market universe")
        else:
            codes=list(dict.fromkeys(args.codes))
        if any(not re.fullmatch(r"[0-9A-Z]{6}",c) for c in codes):
            raise KiwoomError("Invalid code in request")
        started=datetime.now(KST)
        records={}
        for idx in range(0,len(codes),args.batch_size):
            batch=codes[idx:idx+args.batch_size]
            try:
                records.update(fetch_batch(client,batch,args.venue,market_map))
            except KiwoomError as exc:
                print(f"Batch {idx//args.batch_size+1} failed: {exc}")
            if args.all and (idx//args.batch_size+1)%10==0:
                print(f"Progress: {len(records)}/{len(codes)} rows")
        for row in records.values():
            row["target_slot_kst"] = args.slot
        missing=set(codes)-set(records)
        if not args.all:
            print("Code   Date        Last trade   Price(KRW)   Change(%)      Volume   Turnover(100M)   Cap(100M)")
            for r in records.values():
                print(f'{r["code"]:<6} {r["trade_date"]}  {r["last_trade_time"]:>8}  {r["price_won"]:>11,}  '
                      f'{r["change_pct"]:>9}  {r["volume_shares"]:>12,}  '
                      f'{r["turnover_million_won"]/100:>13,.2f}  {str(r["market_cap_100m_won"]):>9}')
        prior=sum(r["date_status"]=="prior_session" for r in records.values())
        if args.save and records:
            folder=ROOT/".kiwoom-private"/"snapshots"
            folder.mkdir(parents=True,exist_ok=True)
            state="partial" if missing else ("prior_session" if prior else "complete")
            dest=folder/f'{started.strftime("%Y%m%d_%H%M%S_%f")}_{args.slot}_{args.venue}_{state}.csv'
            with dest.open("w", encoding="utf-8-sig",newline="") as f:
                w=csv.DictWriter(f,fieldnames=FIELDS);w.writeheader();w.writerows(records.values())
            print("Private local CSV:",dest)
        print(f"Received {len(records)}/{len(codes)}; missing {len(missing)}; prior-session dates {prior}.")
        if missing:
            print("Missing codes:", " ".join(sorted(missing)[:25]))
        print("Capture start:",started.isoformat(), "end:",datetime.now(KST).isoformat())
        print("Quote time is the source last trade time, not capture time. A prior-session date is not live data.")
        print("No website or repository data changed.")
        if args.require_today and prior:
            print("Freshness check failed: prior-session quotes must not be treated as today\'s market data.")
        return 1 if missing or (args.require_today and prior) else 0
    except KiwoomError as exc:
        print("Snapshot failed:",exc)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
