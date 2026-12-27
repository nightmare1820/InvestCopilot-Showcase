from invest.data import load_json
from unittest import TestCase

from invest.data import DataError
from invest.portfolio_performance import evaluate


class PerformanceTests(TestCase):
    def test_cashflows(self):
        d = load_json("docs/examples/performance.json")
        r = evaluate(d)
        self.assertAlmostEqual(r["twr_pct"], 8)
        self.assertAlmostEqual(r["drawdown_pct"], -10)
        self.assertAlmostEqual(r["pnl_cny"], 1200)
        self.assertAlmostEqual(r["net_invested_cny"], 12000)
        self.assertAlmostEqual(r["benchmarks"]["passive"]["excess_pp"], 3)
        self.assertAlmostEqual(r["attribution"]["演练基金"], 1200)
        self.assertEqual(r["recovery_days"], 365)
        self.assertNotIn("twr_pct", evaluate(dict(d, complete=False)))
        with self.assertRaises(DataError):
            evaluate(dict(d, transactions=d["transactions"][:2]))

    def test_nominal_loss(self):
        d = load_json("docs/examples/performance.json")
        d["snapshots"] = [{"date": "2025-12-27", "value": 100}, {"date": "2026-12-27", "value": 45}]
        r = evaluate(dict(d, transactions=[]))
        self.assertAlmostEqual(r["irr_pct"], -55)
        self.assertAlmostEqual(r["principal_loss_pct"], 55)
        self.assertTrue(any("本金亏损观察线" in x for x in r["issues"]))
