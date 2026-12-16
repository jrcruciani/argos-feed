import datetime as dt
import tempfile
import unittest
from pathlib import Path

from engine import Store


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "db"
        self.today = dt.date(2026, 1, 1)
        self.a = {
            "title": "Call for work",
            "url": "https://example.org/art",
            "tags": ["art"],
        }
        self.b = {
            "title": "Tool release",
            "url": "https://example.org/dev",
            "tags": ["code"],
        }

    def op(self, action, **kw):
        return Store(self.db, self.today).apply(action, **kw)

    def test_gate(self):
        first = self.op("ingest", items=[self.a, self.b, self.a])
        self.assertEqual(len(first["cards"]), 2)
        self.assertEqual(self.op("ingest", items=[self.b, self.a]), first)
        self.assertEqual(
            self.op("queue", focus=["code"])["cards"][0]["title"], "Tool release"
        )
        with self.assertRaises(ValueError):
            self.op(
                "ingest",
                items=[dict(self.a, title="New"), dict(self.b, url="file:///tmp")],
            )
        self.assertEqual(self.op("queue"), first)

    def test_review(self):
        x, y = self.op("ingest", items=[self.a, self.b])["cards"]
        with self.assertRaises(ValueError):
            self.op("resolve", keep=[x["id"]], dismiss=["missing"])
        self.assertEqual(self.op("queue")["total"], 2)
        self.op("resolve", keep=[x["id"]], dismiss=[y["id"]])
        self.assertEqual(self.op("ingest", items=[self.a, self.b])["total"], 0)
        self.assertEqual(self.op("feed")["cards"], [x])
        self.op("vote", id=x["id"], vote="up")
        more = self.op(
            "ingest", items=[dict(self.b, title="Other"), dict(self.a, title="Another")]
        )
        self.assertEqual(more["cards"][0]["title"], "Another")
        with self.assertRaises(ValueError):
            self.op("vote", id=y["id"], vote="up")
        self.op("vote", id=x["id"], vote="down")
        self.assertEqual(self.op("queue")["cards"][0]["title"], "Other")

    def test_expired(self):
        r = self.op(
            "ingest",
            items=[
                self.a,
                dict(self.b, deadline="2026-01-02"),
                dict(self.b, deadline="2025-12-31"),
            ],
            focus=["art"],
        )
        self.assertEqual(r["total"], 2)
        self.assertEqual(r["cards"][0]["deadline"], "2026-01-02")

    def test_cli(self):
        import json
        import subprocess
        import sys

        def call(args, items):
            return subprocess.run(
                [sys.executable, "feed.py", "--state", str(self.db), *args],
                input=json.dumps(items),
                capture_output=True,
                text=True,
            )

        self.assertNotEqual(call(["gate"], []).returncode, 0)
        first = call(["gate"], [self.a])
        self.assertEqual(first.returncode, 0)
        x = json.loads(first.stdout)["cards"][0]
        self.op("resolve", keep=[x["id"]])
        self.assertEqual(
            json.loads(call(["gate"], [self.a]).stdout), {"wakeAgent": False}
        )
        self.assertIn("Call for work", call(["html"], []).stdout)

    def test_html(self):
        from feed import render

        x = self.op(
            "ingest",
            items=[dict(self.a, title="<script>bad</script>", summary="A & B")],
        )
        html = render(x)
        self.assertNotIn("<script>", html)
        self.assertIn("A &amp; B", html)

    def test_inputs(self):
        for item in [
            {},
            dict(self.a, url="https://name:pwd@example.org"),
            dict(self.a, deadline="bad"),
            dict(self.a, tags="x"),
            dict(self.b, url="javascript:alert(1)"),
        ]:
            with self.assertRaises(ValueError):
                self.op("ingest", items=[item])

    def test_review_race_and_variants(self):
        item = self.op("ingest", items=[self.a])["cards"][0]
        k = item["id"]
        self.op("resolve", keep=[k])
        self.assertRaises(ValueError, self.op, "resolve", dismiss=[k])
        self.assertEqual(
            self.op("ingest", items=[dict(self.a, tags=["ART", "art"])])["total"], 0
        )
        self.assertEqual(
            self.op("ingest", items=[dict(self.a, deadline="2026-03-01")])["total"], 1
        )
        self.assertRaises(
            ValueError, self.op, "ingest", items=[dict(self.a, deadline="20260301")]
        )

    def test_bad_args(self):
        for x in [0, True, 50]:
            self.assertRaises(ValueError, self.op, "queue", limit=x)
        self.assertRaises(ValueError, self.op, "queue", vote="up")
        self.assertRaises(
            ValueError,
            self.op,
            "ingest",
            items=[dict(self.a, url="https://example.org:bad/")],
        )
