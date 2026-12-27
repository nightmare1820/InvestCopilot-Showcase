"""离线发布检查。只使用虚构数据和临时目录。"""
import ast
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from invest.cli import main
from invest.data import DataError, ROOT, load_json
from invest.dashboard import page
from invest.portfolio_risk import evaluate
from invest.records import source


class Boundaries(TestCase):
    def setUp(self):
        self.sample = load_json("docs/examples/small-funds.json")

    def test_no_package_or_transport(self):
        for p in [ROOT / "run.py", *(ROOT / "invest").rglob("*.py")]:
            for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    if node.level:
                        continue
                    names = [node.module]
                elif isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                else:
                    continue
                for name in names:
                    base = name.split(".")[0]
                    self.assertIn(base, sys.stdlib_module_names | {"invest"})
                    self.assertNotIn(base, {"socket", "http", "subprocess", "ftplib", "webbrowser"})
                    if base == "urllib":
                        self.assertEqual(name, "urllib.parse")

    def test_paths(self):
        for name in ("../account.json", "docs/examples/../../data/private/x.json",
                     "config/profile.json", "file:///tmp/test.json", "docs/examples/x.yaml"):
            with self.subTest(name=name), self.assertRaises(DataError):
                load_json(name)

    def test_untrusted_input(self):
        with TemporaryDirectory() as tmp, patch("invest.data.ROOT", Path(tmp)):
            p = Path(tmp) / "docs/examples/sample.json"
            p.parent.mkdir(parents=True)
            for text in ('{"mode":"actual"}', '{"mode":"demo","mode":"demo"}',
                         '{"mode":"demo","rows":[{"mode":"actual"}]}',
                         '{"mode":"demo","v":NaN}', '{"mode":"demo","v":"<img>"}'):
                p.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaises(DataError):
                    load_json("docs/examples/sample.json")

    def test_untrusted_sources(self):
        for url in ["file:///tmp/info", "https://name@example.org", "http://example.org", "not a URL"]:
            with self.assertRaises(DataError):
                source(url)

    def test_missing_exposure_is_visible(self):
        self.sample["assets"] = {}
        r = evaluate(self.sample)
        self.assertEqual(r["current"]["unknown"]["classes"], 100)
        self.assertFalse(r["current"]["overlap"])
        self.assertIsNone(r["current"]["stress"]["严重危机"]["cny"])
        self.assertIn("无数据", page(dict(r, mode="demo", as_of=self.sample["as_of"])))

    def test_no_input_replay(self):
        self.sample["holdings"][0].update(account="private-name", note="do-not-share")
        out = json.dumps(evaluate(self.sample))
        self.assertNotIn("private-name", out)
        self.assertNotIn("do-not-share", out)
        self.assertNotIn("trade_cny", out)

    def test_alias_or_disclosure_mismatch(self):
        self.sample["assets"]["宽基甲"]["mode"] = "actual"
        with self.assertRaises(DataError):
            evaluate(self.sample)
        del self.sample["assets"]["宽基甲"]["mode"]
        self.sample["assets"]["宽基甲"]["exposure"]["available"] = "2025-01-01"
        with self.assertRaises(DataError):
            evaluate(self.sample)

    def test_unknown_future_or_untrusted_file_rejected(self):
        self.sample["snapshot"] = "other.json"
        with self.assertRaises(DataError):
            evaluate(self.sample)
        del self.sample["snapshot"]
        self.sample["assets"]["宽基甲"]["exposure"]["classes"]["equity"] = 1
        with self.assertRaises(DataError):
            evaluate(self.sample)

    def test_html_escapes_names(self):
        r = evaluate(self.sample)
        r["current"]["holdings"][0]["symbol"] = "<tag>"
        html = page(dict(r, mode="demo", as_of=self.sample["as_of"]))
        self.assertNotIn("<tag>", html)
        self.assertIn("&lt;tag&gt;", html)
        self.assertIn("default-src 'none'", html)
        self.assertNotIn("<script", html.lower())

    def test_reproduce_published_example(self):
        with TemporaryDirectory() as tmp, patch("invest.records.local_dir", return_value=Path(tmp)), redirect_stdout(StringIO()):
            with patch("socket.socket", side_effect=AssertionError("Unexpected network")):
                self.assertEqual(main(["portfolio","risk","--file","docs/examples/small-funds.json"]), 0)
            for ext, dest in (("md","demo-result.md"), ("json","demo-result.json"), ("html","demo.html")):
                generated = next(Path(tmp).glob("*." + ext)).read_text(encoding="utf-8")
                self.assertEqual(generated, (ROOT / "docs" / dest).read_text(encoding="utf-8"))

    def test_remaining_examples(self):
        for command, sample in [
            ("portfolio risk", "risk"), ("portfolio performance", "performance"),
            ("audit", "audit"), ("fund", "fund"), ("bond-review", "bond"),
            ("evidence", "evidence"), ("alerts", "alerts")
        ]:
            with self.subTest(command=command), TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                with patch("invest.records.local_dir", return_value=Path(tmp)), patch("socket.socket", side_effect=AssertionError):
                    self.assertEqual(main(command.split() + ["--file", "docs/examples/" + sample + ".json"]), 0)
                report = next(Path(tmp).glob("*.md")).read_text(encoding="utf-8")
                self.assertIn("虚构演练", report)
                self.assertIn("不构成投资建议", report)
                self.assertNotIn("适合买入", report)

    def test_release_inputs_are_synthetic(self):
        directory = ROOT / "docs" / "examples"
        files = sorted(directory.glob("*.json"))
        self.assertEqual(len(files), 8)
        for path in files:
            sample = load_json(path.relative_to(ROOT))
            self.assertEqual(sample["mode"], "demo")
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("@", text)
            self.assertNotIn("data/private", text)
            self.assertNotIn("https://", text.replace("https://example.org/", ""))
        root = json.loads((ROOT / "docs/demo-result.json").read_text(encoding="utf-8"))
        self.assertEqual(root["mode"], "demo")
        self.assertNotIn("inputs", root)
        self.assertNotIn("profile", root)

    def test_private_output_is_separate(self):
        from invest.records import publish
        with TemporaryDirectory() as tmp, patch("invest.data.ROOT", Path(tmp)), redirect_stdout(StringIO()):
            publish("example", dict(mode="actual", as_of="2025-01-01", account="test-omitted"), {}, ["text"], "test")
            folder = Path(tmp) / "data/results/actual"
            self.assertEqual({p.suffix for p in folder.iterdir()}, {".txt", ".json"})
            self.assertNotIn("test-omitted", next(folder.glob("*.json")).read_text(encoding="utf-8"))
            self.assertFalse((folder.parent / "demo").exists())
