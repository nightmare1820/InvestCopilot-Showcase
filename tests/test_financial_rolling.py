import unittest

from invest.analytics import financial


def point(end, value, period="annual", start=None, half=None, filed=None, unit="CNY"):
    return {"as_of": end, "value": value, "source": "虚构财报", "period": period, "start": start,
            "half": half, "reported_at": filed, "unit": unit}


def pack(**series):
    return {"market": "HK", "date": "2026-12-06", "data": {
        "financials": {name: {"value": rows} for name, rows in series.items()},
    }}


class FinancialRollingTests(unittest.TestCase):
    def test_full_year_plus_matched_halves_and_publication_dates(self):
        source = [
            point("2025-12-31", 500, "annual", "2025-01-01", filed="2026-03-24"),
            point("2025-06-30", 200, "half_year", "2025-01-01", "H1", "2025-08-25"),
            point("2026-06-30", 160, "half_year", "2026-01-01", "H1", "2026-08-27"),
        ]
        outputs = financial.analyze(pack(net_income=source))
        record = outputs["ttm_net_income"]
        self.assertEqual(record["value"], 460)
        self.assertEqual(record["reported_at"], "2026-08-27")
        self.assertEqual(record["basis"], "annual_plus_matched_interim")
        self.assertEqual([r["coefficient"] for r in record["inputs"]], [1, 1, -1])
        self.assertAlmostEqual(outputs["net_income_latest_yoy"]["value"], -20)

    def test_half_is_not_a_quarter_and_older_fcf_does_not_replace_latest(self):
        revenue = [point("2026-09-30", 891, "quarterly")]
        quarters = [
            point("2025-12-31", 1, "quarterly"), point("2026-03-31", 2, "quarterly"),
            point("2026-06-30", 3, "quarterly"), point("2026-09-30", 4, "quarterly"),
        ]
        output = financial.analyze(pack(revenue=revenue, net_income=quarters,
                                        free_cash_flow=[*quarters[:2], point("2026-06-30", 3, "half_year", half="H1"), quarters[3]]))
        self.assertEqual(output["ttm_net_income"]["value"], 10)
        self.assertIsNone(output["ttm_free_cash_flow"]["value"])

    def test_nine_month_cumulative_formula_when_quarters_are_unavailable(self):
        def ytd(end, value, start, filed):
            return {**point(end, value, "year_to_date", start, filed=filed), "months": 9}

        rows = [
            point("2025-12-31", 300, start="2025-01-01", filed="2026-04-09"),
            ytd("2025-09-30", 210, "2025-01-01", "2025-11-15"),
            ytd("2026-09-30", 150, "2026-01-01", "2026-11-18"),
        ]
        metric = financial.analyze(pack(operating_cash_flow=rows))["ttm_operating_cash_flow"]
        self.assertEqual(metric["value"], 240)
        self.assertEqual(metric["reported_at"], "2026-11-18")
        self.assertEqual(metric["basis"], "annual_plus_matched_interim")

    def test_liability_red_flag_uses_five_percent_materiality(self):
        source = {"revenue": [point("2025-12-31", 100)], "shareholders_equity": [point("2025-12-31", 100)]}
        old_debt = point("2024-12-31", 1)
        below = financial.analyze(pack(**source, interest_bearing_debt=[point("2025-12-31", 3), old_debt]))
        at = financial.analyze(pack(**source, interest_bearing_debt=[point("2025-12-31", 5), old_debt]))
        self.assertEqual(below["red_flag_debt_growth"]["status"], "未触发")
        self.assertIn("5%", below["red_flag_debt_growth"]["note"])
        self.assertEqual(at["red_flag_debt_growth"]["status"], "触发")

if __name__ == "__main__":
    unittest.main()
