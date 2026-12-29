"""Ensure both interactive photo examples describe the SQLite receipts exactly."""
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import tempfile
import unittest

from opendune import __version__
from opendune.contracts import artifact, read
from opendune.runner import verify

ROOT = Path(__file__).resolve().parents[1]
PHOTOS = ROOT / "examples/photos"


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.ids = []
        self.links = []
        self.history = {}
        self.current = None
        self.field = None
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if "id" in data:
            self.ids.append(data["id"])
        if data.get("href", "").startswith("#"):
            self.links.append(data["href"][1:])
        for attr in ("for", "data-copy"):
            if attr in data:
                self.links.append(data[attr])
        if data.get("class", "").startswith("history "):
            self.current = data["class"].split()[1]
            self.history[self.current] = {"rows": [], "verdict": ""}
        if self.current and tag == "li":
            self.history[self.current]["rows"].append([])
        if self.current and tag in ("code", "b", "span"):
            self.field = tag

    def handle_data(self, data):
        if self.current and self.field:
            history = self.history[self.current]
            if self.field == "b":
                history["verdict"] = data
                self.current = None
            else:
                history["rows"][-1].append(data)

    def handle_endtag(self, tag):
        if self.field == tag:
            self.field = None


class Website(unittest.TestCase):
    def test_examples_follow_the_real_observer(self):
        cases = {}
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("bound", "restore", "twin"):
                receipt = Path(tmp) / name
                sql = PHOTOS / (name + ".sql")
                decision = verify(PHOTOS / "plan.json", (PHOTOS / "plan.sha256").read_text().strip(),
                                  PHOTOS / "requirements.json", sql, receipt, artifact(sql))
                event = read(receipt)["observations"][0]
                cases[name] = (decision["verdict"], event["trace"]["writes"])

        for path, actions in (("index.html", ("Stop sharing", "Resume sharing")),
                              ("zh/index.html", ("停止分享", "恢复分享"))):
            with self.subTest(path=path):
                html = (ROOT / "docs" / path).read_text(encoding="utf-8")
                page = Page(html)
                self.assertEqual(len(page.ids), len(set(page.ids)))
                self.assertFalse(set(page.links) - set(page.ids))
                metadata = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
                self.assertEqual(json.loads(metadata[1])["version"], __version__)
                expected = {}
                for name, (verdict, writes) in cases.items():
                    rows = [[f"{w['seq']:02d}", "/".join(w["key"]),
                             actions[int(w["value"]["shared"])]] for w in writes]
                    expected[name] = {"verdict": verdict, "rows": rows}
                self.assertEqual(page.history, expected)


if __name__ == "__main__":
    unittest.main()
