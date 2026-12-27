from invest.data import load_json
from unittest import TestCase

from invest.analytics.financial import analyze
from invest.analytics.fraud import models, screen
from invest.evidence import review
from invest.records import day


class EvidenceTests(TestCase):
    def test_cutoff_and_duplicates(self):
        a = load_json("docs/examples/evidence.json")
        self.assertEqual(review(a)["origins"], 1)
        self.assertEqual(review(a)["topics"]["investigations"]["status"], "重大风险")
        a["as_of"] = "2020-05-13"
        self.assertEqual(review(a)["topics"], {})

    def test_conflict_and_missing(self):
        spec = load_json("docs/examples/audit.json")
        p = spec["pack"]
        r = screen(p, analyze(p), spec)
        self.assertTrue(r["verification"]["topics"]["channel"]["conflict"])
        self.assertEqual(r["grade"], "较高风险")
        self.assertTrue(r["issues"])
        p["data"]["profile"]["industry"]["value"] = "Banking"
        self.assertEqual(screen(p, analyze(p))["checks"]["days"]["value"], "不适用")

    def test_models(self):
        sample = dict(
            url="https://example.org",
            available="2025-01-01",
            ratios=dict(WC_TA=1, RE_TA=0, EBIT_TA=0, MVE_TL=0, Sales_TA=0),
        )
        for fin, sector, expected in [(True, "银行", None), (False, "消费", None), (False, "制造", 1.2)]:
            self.assertEqual(
                models({"Altman Z": sample}, day("2026-01-01"), fin, sector)["Altman Z"]["value"],
                expected,
            )
