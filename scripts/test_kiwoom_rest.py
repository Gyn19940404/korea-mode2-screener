import unittest
from datetime import date
from unittest.mock import patch
from kiwoom_rest import KiwoomClient, KiwoomError, parse_chart

ROW = {"dt":"20261217", "open_pric":"+70000", "high_pric":"71000",
       "low_pric":"69500", "cur_prc":"-70500", "trde_qty":"100000",
       "trde_prica":"7021"}

class TestKiwoom(unittest.TestCase):
    def test_parse_units(self):
        result = parse_chart(ROW, "005930", "KRX", False, False)
        self.assertEqual(result, ("005930","KRX",0,0,"2026-12-17",70000,71000,69500,70500,100000,7021000000))

    def test_missing_amount_is_not_zero(self):
        with self.assertRaises(KiwoomError):
            parse_chart({**ROW,"trde_prica":""}, "005930", "KRX", False, False)

    def test_daily_venue_and_serialization(self):
        c = KiwoomClient("fake", "fake")
        with patch.object(c, "pages", return_value=iter([[ROW]])) as pages:
            self.assertEqual(c.daily("005930","NXT",date(2026,12,17),1)[0][1], "NXT")
            pages.assert_called_once_with("ka10081", {"stk_cd":"005930_NX","base_dt":"20261217","upd_stkpc_tp":"0"})

    def test_read_only_allowlist(self):
        c = KiwoomClient("fake", "fake")
        with self.assertRaises(KiwoomError):
            list(c.pages("not-allowed", {}))

    def test_future_rows_not_used(self):
        c = KiwoomClient("fake", "fake")
        with patch.object(c, "pages", return_value=iter([[ROW]])):
            with self.assertRaises(KiwoomError):
                c.daily("005930","KRX",date(2026,12,16),1)

if __name__ == "__main__":
    unittest.main()
