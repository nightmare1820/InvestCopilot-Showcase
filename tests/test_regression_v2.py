from invest.data import load_json
from datetime import date
from unittest import TestCase

from invest.analytics.financial import analyze
from invest.analytics.fraud import models, screen
from invest.analytics.model_inputs import annual_models
from invest.data import DataError
from invest.policy import enforce
from invest.portfolio_performance import evaluate as performance
from invest.portfolio_risk import evaluate


class Scenarios(TestCase):
    def test_model_inputs(self):
        f = dict(
            sales=80,
            ar=12,
            current_assets=45,
            current_liabilities=25,
            assets=100,
            ppe=30,
            inventory=22,
            gross_profit=16,
            cash=10,
            short_investments=3,
            investments_advances=1,
            long_investments=2,
            short_debt=5,
            long_debt=8,
            preferred=0,
            liabilities=50,
            retained=10,
            ebit=5,
            equity_market_value=100,
            income_before_extraordinary=4,
            cfo=4,
            earnings=4,
            issue=0,
            sga=9,
            depreciation=2,
            depreciable_base=35,
        )
        a = [
            dict(
                fields=f,
                unit="CNY",
                period_end=f"{y}-12-31",
                available=f"{y + 1}-01-30",
                url="https://example.org",
            )
            for y in (2024, 2023, 2022)
        ]
        d = date(2025, 5, 1)
        r = annual_models(a, d, {"rate": 0.01, "source": "https://example.org/sample"})
        m = models(r, d, False, "制造")
        self.assertAlmostEqual(m["Altman Z"]["value"], 2.545)
        self.assertAlmostEqual(m["Beneish M"]["value"], -2.48)
        self.assertGreater(m["Dechow F"]["value"], 0)
        self.assertNotIn("Beneish M", annual_models(a[:1], d))
        self.assertFalse(annual_models(a, date(2020, 2, 1)))
        with self.assertRaises(DataError):
            annual_models(a + [a[0]], d)

    def test_expansion(self):
        p = load_json("docs/examples/audit.json")["pack"]
        p["data"]["financials"]["inventory"] = p["data"]["financials"].pop("accounts_receivable")
        r = screen(p, analyze(p))
        self.assertEqual(r["checks"]["red_flag_inventory"]["value"], "触发")
        self.assertNotIn(r["grade"], ("较高风险", "重大风险"))

    def test_account_total(self):
        rows = [dict(symbol="CORE", asset_type="fund", sleeve="core", weight_pct=50)]
        for i in range(3):
            rows.append(dict(symbol=f"S{i}", asset_type="stock", sleeve="flexible", weight_pct=4))
        rows.append(dict(symbol="F", asset_type="fund", sleeve="flexible", weight_pct=38))
        with self.assertRaisesRegex(DataError, "合计"):
            enforce(rows)
        rows[3].update(weight_pct=2)
        rows[-1].update(weight_pct=40)
        enforce(rows)
        rows[2].update(issuer="S0")
        with self.assertRaisesRegex(DataError, "单股"):
            enforce(rows)
        rows[2].pop("issuer")
        for key in ("leveraged_inverse", "theme", "borrowed"):
            with self.assertRaises(DataError):
                enforce([*rows[:-1], dict(rows[-1], **{key: True})])

    def test_severe(self):
        d = load_json("docs/examples/risk.json")
        d["targets"].update(GLOBAL=45, DEBT=0)
        block = evaluate(d)["target"]
        self.assertTrue(any("严重危机" in x for x in block["violations"]))
        self.assertEqual(block["groups"]["classes"]["equity"], 95)

    def test_no_flow_gain(self):
        d = load_json("docs/examples/performance.json")
        d["snapshots"][1]["value"] = 12000
        d["snapshots"][2]["value"] = 12000
        d["snapshots"][2].pop("positions")
        r = performance(d)
        self.assertEqual(r["twr_pct"], 0)
        self.assertAlmostEqual(r["irr_pct"], 0)
        self.assertEqual(r["pnl_cny"], 0)
        self.assertEqual(r["attribution"], {})
