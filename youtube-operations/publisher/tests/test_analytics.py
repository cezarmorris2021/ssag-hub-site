import unittest
from unittest.mock import Mock
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from analytics import fetch_report, validate_dates
CHANNEL="UC1234567890123456789012"
class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.data=Mock()
        self.data.channels().list().execute.return_value={"items":[{"id":CHANNEL,"snippet":{"title":"Fixture"}}]}
        self.analytic=Mock()
        self.query=self.analytic.reports().query
    def test_actual_rows_preserved(self):
        self.query().execute.return_value={"columnHeaders":[{"name":"day"},{"name":"views"}],"rows":[["2026-01-01",0]]}
        r=fetch_report(self.data,self.analytic,CHANNEL,"2026-01-01","2026-01-02")
        self.assertEqual(r["rows"],[["2026-01-01",0]])
        self.assertEqual(self.query.call_args.kwargs["ids"],"channel==MINE")
    def test_absent_rows_not_invented(self):
        self.query().execute.return_value={"columnHeaders":[{"name":"day"}]}
        r=fetch_report(self.data,self.analytic,CHANNEL,"2026-01-01","2026-01-02")
        self.assertEqual(r["status"],"ANALYTICS_API_NO_ROWS")
        self.assertEqual(r["rows"],[])
    def test_wrong_channel_never_queries(self):
        self.query.reset_mock()
        with self.assertRaisesRegex(RuntimeError,"mismatch"):
            fetch_report(self.data,self.analytic,"UC9999999999999999999999","2026-01-01","2026-01-02")
        self.query.assert_not_called()
    def test_invalid_dates(self):
        with self.assertRaises(ValueError):validate_dates("2026-01-02","2026-01-01")
    def test_malformed_response(self):
        self.query().execute.return_value={"rows":[["x",3]]}
        with self.assertRaisesRegex(RuntimeError,"headers"):fetch_report(self.data,self.analytic,CHANNEL,"2026-01-01","2026-01-02")
if __name__=="__main__":unittest.main()
