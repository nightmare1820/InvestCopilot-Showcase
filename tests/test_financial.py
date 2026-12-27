import unittest

from invest.analytics.financial import analyze


def statements(values, as_of="2026-07-01"):
    fields = {}
    for field, series in values.items():
        fields[field] = {"value": [
            {"as_of": f"{year}-12-31", "value": value, "unit": unit, "source": "财报", "period": "annual",
             **({"reported_at": published} if published is not None else {})}
            for year, value, unit, published in series
        ]}
    return {"date": as_of, "market": "CN", "data": {"financials": fields}}


def money(*values):
    return [(2025 - i, value, "CNY", None) for i, value in enumerate(values)]


class FinancialTests(unittest.TestCase):
    def test_nine_piotroski_signals_and_data_gaps(self):
        fields = {
            "revenue": money(115, 105, 100), "gross_profit": money(60, 45, 40),
            "net_income": money(24, 17, 20), "operating_cash_flow": money(35, 22, 25),
            "total_assets": money(98, 95, 96), "current_assets": money(30, 26, 20),
            "current_liabilities": money(12, 14, 10), "long_term_debt": money(15, 22, 24),
            "equity_issuance": money(0),
        }
        signal = analyze(statements(fields))["piotroski_score"]
        self.assertEqual(signal["value"], 9)
        self.assertEqual(signal["observed_signals"], 9)
        del fields["equity_issuance"]
        signal = analyze(statements(fields))["piotroski_score"]
        self.assertIsNone(signal["value"])
        self.assertEqual(signal["observed_signals"], 8)
        self.assertEqual(signal["observed_points"], 8)

    def test_true_fiscal_endpoints_with_currency_and_publication_dates(self):
        payload = statements({
            "revenue": money(200, 160, 150, 125, 110, 100),
            "gross_profit": [(2025, 80, "CNY", "2026-07-02"), (2024, 60, "CNY", None)],
            "net_income": [(2025, 20, "USD", None), (2024, 20, "CNY", None)],
            "operating_cash_flow": money(20, 20),
        })
        metrics = analyze(payload)
        self.assertAlmostEqual(metrics["revenue_cagr_5y"]["value"], (2 ** 0.2 - 1) * 100)
        self.assertIsNone(metrics["gross_margin"]["value"])
        self.assertIsNone(metrics["net_cash_ratio"]["value"])
        self.assertIsNone(metrics["net_income_cagr_3y"]["value"])

    def test_reported_roe_and_all_red_flag_states(self):
        payload = statements({
            "revenue": money(110, 100, 95),
            "accounts_receivable": money(60, 30),
            "inventory": money(0, 20),
            "reported_roe": [(2025, 32.53, "%", None)],
            "audit_opinion": [(2025, "带强调事项段的无保留意见", None, None)],
        })
        metrics = analyze(payload)
        self.assertEqual(metrics["reported_roe_annual"]["value"], 32.53)
        self.assertEqual(metrics["red_flag_accounts_receivable"]["status"], "触发")
        self.assertEqual(metrics["red_flag_inventory"]["status"], "未触发")
        self.assertEqual(metrics["red_flag_goodwill"]["status"], "数据不足")
        self.assertEqual(metrics["red_flag_audit_opinion"]["status"], "触发")


if __name__ == "__main__":
    unittest.main()
