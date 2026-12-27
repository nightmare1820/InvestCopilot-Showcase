from datetime import date, timedelta
import unittest

from invest.analytics import fund, risk


def _daily_rows():
    asset = benchmark = 100.0
    start = date(2018, 12, 31)
    for offset in range(2_900):
        day = start + timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        index_return = (.012 if offset % 3 else -.020)
        benchmark *= 1 + index_return
        asset *= 1 + 1.5 * index_return
        yield day, asset, benchmark


def _field(rows, source):
    return {"value": rows, "source": source, "as_of": "2026-12-04", "unit": "CNY"}


def _pack():
    asset, benchmark = [], []
    for day, price, index in _daily_rows():
        asset.append({"value": price, "as_of": day.isoformat()})
        benchmark.append({"value": index, "as_of": day.isoformat()})
    return {"data": {"quotes": {
        "price_history": _field(asset, "测试复权价格"),
        "adjusted_nav_history": _field(asset, "测试复权净值"),
        "benchmark_history": _field(benchmark, "测试市场指数"),
    }}}


class RiskTests(unittest.TestCase):
    def test_beta_aligns_returns_and_ma200_has_expected_basis(self):
        pack = _pack()
        result = risk.analyze(pack)
        self.assertAlmostEqual(result["beta_5y"]["value"], 1.5, places=12)
        self.assertLess(result["max_drawdown_5y"]["value"], 0)
        recent = pack["data"]["quotes"]["price_history"]["value"][-200:]
        expected_mean = sum(row["value"] for row in recent) / 200
        self.assertAlmostEqual(result["ma200"]["value"], expected_mean, places=12)
        self.assertAlmostEqual(
            result["distance_to_ma200"]["value"], (recent[-1]["value"] / expected_mean - 1) * 100, places=12,
        )

    def test_missing_full_horizon_is_not_relabelled(self):
        pack = _pack()
        pack["data"]["quotes"]["price_history"]["value"] = pack["data"]["quotes"]["price_history"]["value"][-265:]
        result = risk.analyze(pack)
        self.assertIsNotNone(result["annualized_volatility_1y"]["value"])
        self.assertIsNone(result["annualized_volatility_3y"]["value"])
        self.assertIn("3 年前", result["annualized_volatility_3y"]["reason"])


class FundTests(unittest.TestCase):
    def test_fund_expenses_report_subtotal_when_service_fee_is_unknown(self):
        pack = _pack()
        pack["data"]["profile"] = {
            "management_fee": _field(.15, "测试管理费"),
            "custody_fee": _field(.05, "测试托管费"),
        }
        result = fund.analyze(pack)
        self.assertAlmostEqual(result["management_custody_fee"]["value"], .20)
        self.assertIsNone(result["all_in_fee"]["value"])
        self.assertGreater(result["tracking_error_5y"]["value"], 0)
        self.assertEqual(result["sharpe_5y"]["risk_free_rate_pct"], 0)
        pack["data"]["profile"]["sales_service_fee"] = _field(0, "测试销售服务费")
        result = fund.analyze(pack)
        self.assertAlmostEqual(result["recurring_fee_subtotal"]["value"], .20)
        self.assertIsNone(result["all_in_fee"]["value"])
        pack["data"]["profile"]["disclosed_expense_ratio"] = _field(.22, "资料概要")
        self.assertAlmostEqual(fund.analyze(pack)["all_in_fee"]["value"], .22)
