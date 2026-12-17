"""Read-only Kiwoom domestic daily charts. Never submits orders."""
from __future__ import annotations

import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from getpass import getpass

import requests

KST = timezone(timedelta(hours=9))
DOMAINS = {"live": "https://api.kiwoom.com", "mock": "https://mockapi.kiwoom.com"}
ROUTES = {"ka10081": ("/api/dostk/chart", "stk_dt_pole_chart_qry"),
          "ka11081": ("/api/dostk/chart", "result_list"),
          "ka10099": ("/api/dostk/stkinfo", "list")}
SUFFIX = {"KRX": "", "NXT": "_NX", "SOR": "_AL"}

class KiwoomError(RuntimeError):
    pass

def integer(value, field):
    text = str(value).strip().replace(",", "")
    if not re.fullmatch(r"[+-]?\d+", text):
        raise KiwoomError(f"Missing or invalid numeric field: {field}")
    return abs(int(text))

def parse_chart(row, code, venue, regular, adjusted):
    raw_date = str(row.get("dt", ""))
    try:
        day = datetime.strptime(raw_date, "%Y%m%d").date().isoformat()
    except ValueError:
        raise KiwoomError("Invalid daily chart date") from None
    nums = [integer(row.get(k), k) for k in
            ("open_pric", "high_pric", "low_pric", "cur_prc", "trde_qty", "trde_prica")]
    o, h, l, c, v, amount_million = nums
    if v and (min(o, h, l, c) <= 0 or l > min(o, c) or h < max(o, c)):
        raise KiwoomError("Inconsistent daily OHLC")
    # Source reports amount in million KRW, not exact won precision.
    return (code, venue, int(regular), int(adjusted), day, o, h, l, c, v,
            amount_million * 1_000_000)

class KiwoomClient:
    def __init__(self, app_key, secret, mode="live", session=None):
        if not app_key or not secret:
            raise KiwoomError("Missing Kiwoom App Key / App Secret")
        if mode not in DOMAINS:
            raise KiwoomError("Invalid mode")
        self.base = DOMAINS[mode]
        self.mode = mode
        self._app = app_key
        self._secret = secret
        self._session = session or requests.Session()
        self._token = None
        self._last_call = 0.0

    def _post(self, path, body, headers=None):
        # Sequential pacing below both live chart and mock per-TR limits.
        interval = 1.1 if self.mode == "mock" else 0.42
        for attempt in range(3):
            time.sleep(max(0, interval - (time.monotonic() - self._last_call)))
            self._last_call = time.monotonic()
            try:
                res = self._session.post(self.base + path, json=body,
                    headers={"Content-Type": "application/json;charset=UTF-8", **(headers or {})},
                    timeout=(10, 30), allow_redirects=False)
            except requests.RequestException:
                if attempt == 2:
                    raise KiwoomError("Kiwoom network request failed") from None
                time.sleep(2 ** attempt)
                continue
            if (res.status_code == 429 or res.status_code >= 500) and attempt < 2:
                time.sleep(2 ** (attempt + 1))
                continue
            if not 200 <= res.status_code < 300:
                raise KiwoomError(f"Kiwoom HTTP {res.status_code}; check registered IP and credentials")
            try:
                data = res.json()
            except ValueError:
                raise KiwoomError("Kiwoom returned non-JSON response") from None
            if not isinstance(data, dict):
                raise KiwoomError("Kiwoom returned invalid response shape")
            if str(data.get("return_code")) != "0":
                rc = str(data.get("return_code", "unknown"))
                rc = rc if re.fullmatch(r"\d{1,10}", rc) else "unknown"
                # Never print returned bodies, which may contain credentials/tokens.
                embedded = re.search(r"\[(\d{3,5}):|CODE=(\d{3,5})", str(data.get("return_msg", "")))
                specific = (embedded.group(1) or embedded.group(2)) if embedded else "unknown"
                raise KiwoomError(f"Kiwoom return_code={rc}; detail_code={specific}; check official error guide and IP registration")
            return data, res.headers
        raise KiwoomError("Kiwoom request exhausted retries")

    def authenticate(self):
        data, _ = self._post("/oauth2/token", {
            "grant_type": "client_credentials", "appkey": self._app, "secretkey": self._secret})
        tok = data.get("token")
        if not isinstance(tok, str) or not tok:
            raise KiwoomError("Access token missing")
        self._token = tok

    def pages(self, tr, body, max_pages=30):
        if tr not in ROUTES:
            raise KiwoomError("Only read-only market data TRs are allowed")
        if self._token is None:
            self.authenticate()
        path, field = ROUTES[tr]
        next_key = ""
        seen = set()
        for _ in range(max_pages):
            headers = {"authorization": "Bearer " + self._token, "api-id": tr}
            if next_key:
                headers.update({"cont-yn": "Y", "next-key": next_key})
            data, response_headers = self._post(path, body, headers)
            rows = data.get(field)
            if not isinstance(rows, list):
                raise KiwoomError(f"Missing expected response list: {field}")
            yield rows
            if response_headers.get("cont-yn", "").upper() != "Y":
                return
            next_key = response_headers.get("next-key", "")
            if not next_key or next_key in seen:
                raise KiwoomError("Incomplete or repeated pagination key")
            seen.add(next_key)
        raise KiwoomError("Pagination limit reached")

    def stock_list(self, market):
        if market not in ("KOSPI", "KOSDAQ"):
            raise KiwoomError("Only KOSPI/KOSDAQ supported")
        result = {}
        for page in self.pages("ka10099", {"mrkt_tp": "0" if market == "KOSPI" else "10"}):
            for row in page:
                code = str(row.get("code", ""))
                if not re.fullmatch(r"[0-9A-Z]{6}", code):
                    continue
                result[code] = str(row.get("name", ""))
        if not result:
            raise KiwoomError(f"Empty {market} stock list")
        return result

    def daily(self, code, venue, end_date, days=240, regular=False, adjusted=False):
        if not re.fullmatch(r"[0-9A-Z]{6}", code) or venue not in SUFFIX:
            raise KiwoomError("Invalid stock code or venue")
        if self.mode == "mock" and venue != "KRX":
            raise KiwoomError("Mock mode supports KRX only")
        if not (1 <= days <= 1000):
            raise KiwoomError("days must be 1..1000")
        if isinstance(end_date, str):
            end_date = date.fromisoformat(end_date)
        end = end_date.isoformat()
        tr = "ka11081" if regular else "ka10081"
        body = {"stk_cd": code + SUFFIX[venue], "base_dt": end_date.strftime("%Y%m%d"),
                "upd_stkpc_tp": "1" if adjusted else "0"}
        rows = {}
        for page in self.pages(tr, body):
            for item in page:
                row = parse_chart(item, code, venue, regular, adjusted)
                if row[4] <= end:
                    if row[4] in rows and rows[row[4]] != row:
                        raise KiwoomError("Conflicting daily records")
                    rows[row[4]] = row
            if len(rows) >= days:
                break
        if not rows:
            raise KiwoomError(f"No daily data for {code} {venue}")
        return sorted(rows.values(), key=lambda x: x[4])[-days:]

def local_credentials():
    app = os.environ.get("KIWOOM_APP_KEY") or getpass("Kiwoom App Key (hidden): ")
    secret = os.environ.get("KIWOOM_APP_SECRET") or getpass("Kiwoom App Secret (hidden): ")
    return app.strip(), secret.strip()
