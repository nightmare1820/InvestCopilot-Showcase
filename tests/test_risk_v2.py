from invest.data import load_json
from unittest import TestCase

from invest.data import DataError
from invest.portfolio_risk import evaluate


class ExposureTests(TestCase):
    def setUp(self):
        self.data = load_json("docs/examples/risk.json")

    def test_cross_listing(self):
        r = evaluate(self.data)
        self.assertAlmostEqual(r["current"]["groups"]["issuers"]["演练甲"], 8.6)
        self.assertAlmostEqual(r["target"]["groups"]["issuers"]["演练甲"], 10.2)
        self.assertTrue(any("演练甲" in x for x in r["target"]["alerts"]))
        self.assertTrue(r["target"]["unknown"]["issuers"] > 0)
        self.assertEqual(r["current"]["overlap"][0]["overlap_pct"], 10)
        self.assertAlmostEqual(r["target"]["stress"]["严重危机"]["cny"], -3680)

    def test_missing_and_future(self):
        self.data["assets"]["BROAD"] = {}
        self.assertTrue(evaluate(self.data)["target"]["missing"])
        self.data["assets"]["GLOBAL"]["exposure"]["as_of"] = "2036-12-01"
        with self.assertRaises(DataError):
            evaluate(self.data)

    def test_excess(self):
        self.data["targets"].update(DEBT=42, SAMPLE=7)
        self.assertTrue(evaluate(self.data)["target"]["violations"])
        self.data["targets"].pop("SAMPLE")
        with self.assertRaises(DataError):
            evaluate(self.data)
