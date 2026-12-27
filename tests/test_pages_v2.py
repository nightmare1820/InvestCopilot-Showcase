from invest.data import load_json, settings
from unittest import TestCase

from invest.alerts import scan


class AlertTests(TestCase):
    def test_scan(self):
        d = load_json("docs/examples/alerts.json")
        d["events"].extend(
            [d["events"][0], dict(d["events"][1], date="2030-01-01", url="https://example.net")]
        )
        self.assertFalse(settings("config/alerts.json")["enabled"])
        self.assertEqual([x["level"] for x in scan(d)["events"]], ["重要", "关注"])
