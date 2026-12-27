from invest.data import load_json
"""Check the two intentionally different percentages in the starter example."""

from unittest import TestCase

from invest.portfolio_risk import evaluate


class StarterExampleTests(TestCase):
    def test_two_funds(self):
        data = load_json("docs/examples/small-funds.json")
        self.assertEqual(data["mode"], "demo")
        result = evaluate(data)
        current = result["current"]
        self.assertEqual(result["total"], 500)
        self.assertEqual(current["overlap"][0]["companies"], ["甲公司"])
        self.assertAlmostEqual(current["overlap"][0]["overlap_pct"], 8.0)
        self.assertAlmostEqual(current["groups"]["issuers"]["甲公司"], 10.4)
        self.assertAlmostEqual(current["unknown"]["issuers"], 65.4)
        self.assertAlmostEqual(current["stress"]["全球股票下跌"]["cny"], -121.50)
        self.assertTrue(any("甲公司" in alert for alert in current["alerts"]))
