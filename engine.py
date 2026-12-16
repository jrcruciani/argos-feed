"""Local, source-independent review queue. No network, credentials or model."""

import datetime as dt
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from urllib.parse import urlsplit


def clean(s, n):
    if (
        not isinstance(s, str)
        or not 0 < len(s.strip()) <= n
        or len(s) > n
        or not s.isprintable()
    ):
        raise ValueError("Invalid text")
    return s.strip()


def tags(xs):
    if not isinstance(xs, list) or len(xs) > 12:
        raise ValueError("Invalid tags")
    return sorted(set(clean(x, 40).casefold() for x in xs))


def normalize(row):
    if not isinstance(row, dict) or set(row) - {
        "title",
        "url",
        "tags",
        "deadline",
        "summary",
        "action",
    }:
        raise ValueError("Unknown fields")
    url = clean(row.get("url"), 1024)
    p = urlsplit(url)
    if (
        p.port == 0
        or p.scheme != "https"
        or not p.hostname
        or p.username is not None
        or p.password is not None
        or "\\" in url
        or any(c.isspace() for c in url)
    ):
        raise ValueError("Expected HTTPS source without credentials")
    item = dict(
        title=clean(row.get("title"), 200), url=url, tags=tags(row.get("tags", []))
    )
    for k, n in [("summary", 600), ("action", 200), ("deadline", 10)]:
        if k in row:
            item[k] = clean(row[k], n)
    if (
        "deadline" in item
        and dt.date.fromisoformat(item["deadline"]).isoformat() != item["deadline"]
    ):
        raise ValueError("Use YYYY-MM-DD")
    item["id"] = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()[
        :24
    ]
    return item


def rank(items, today, focus=None, weights=None):
    """Urgency inside a week wins; preferences reorder, never discard."""
    wanted = set(tags([] if focus is None else focus))
    weights = weights or {}

    def key(x):
        left = (
            (dt.date.fromisoformat(x["deadline"]) - today).days
            if x.get("deadline")
            else 10**7
        )
        score = sum(
            3 * (t in wanted) + max(-2, min(2, weights.get(t, 0))) for t in x["tags"]
        )
        return (min(8, left), -score, left)

    return sorted(
        [
            x
            for x in items
            if not x.get("deadline") or x["deadline"] >= today.isoformat()
        ],
        key=key,
    )


class Store:
    def __init__(self, path, today=None):
        self.path = path
        self.today = today or dt.date.today()

    def apply(
        self,
        action,
        *,
        items=None,
        focus=None,
        limit=10,
        keep=None,
        dismiss=None,
        id=None,
        vote=None,
    ):
        if type(limit) is not int or not 1 <= limit <= 25:
            raise ValueError("limit: 1..25")
        if action not in ("ingest", "queue", "resolve", "feed", "vote"):
            raise ValueError("Invalid action")
        if (action != "vote" and (id is not None or vote is not None)) or (
            action != "resolve" and (keep is not None or dismiss is not None)
        ):
            raise ValueError("Unexpected parameters")
        if action == "ingest":
            if not isinstance(items, list) or not 1 <= len(items) <= 100:
                raise ValueError("Provide 1..100 cards, not an empty source")
            items = [normalize(x) for x in items]
        elif items is not None:
            raise ValueError("Unexpected items")
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS cards (id TEXT PRIMARY KEY, data TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', vote INTEGER NOT NULL DEFAULT 0)"
            )
            if items:
                db.executemany(
                    "INSERT OR IGNORE INTO cards(id,data) VALUES (?,?)",
                    [(x["id"], json.dumps(x)) for x in items],
                )
            if action == "resolve":
                changes = []
                for values, state in [(keep, "kept"), (dismiss, "dismissed")]:
                    if values is None:
                        continue
                    if not isinstance(values, list) or len(values) > 100:
                        raise ValueError("Invalid id list")
                    changes.extend((state, clean(k, 24)) for k in values)
                if not changes:
                    raise ValueError("Missing decisions")
                for state, k in changes:
                    if (
                        db.execute(
                            "UPDATE cards SET state=? WHERE id=? AND state='pending'",
                            (state, k),
                        ).rowcount
                        != 1
                    ):
                        raise ValueError("Ids must be unique and pending")
                return {"resolved": len(changes)}
            if action == "vote":
                votes = {"up": 1, "down": -1, "reset": 0}
                if (
                    vote not in votes
                    or db.execute(
                        "UPDATE cards SET vote=? WHERE id=? AND state='kept'",
                        (votes[vote], clean(id, 24)),
                    ).rowcount
                    != 1
                ):
                    raise ValueError("Expected a kept card and a valid vote")
                return {"saved": True}
            weights = Counter()
            for data, weight in db.execute("SELECT data,vote FROM cards WHERE vote<>0"):
                for t in json.loads(data)["tags"]:
                    weights[t] += weight
            sql = (
                "SELECT data FROM cards WHERE state='kept' ORDER BY rowid DESC"
                if action == "feed"
                else "SELECT data FROM cards WHERE state='pending' ORDER BY rowid"
            )
            ordered = rank(
                [json.loads(x[0]) for x in db.execute(sql)], self.today, focus, weights
            )
            return {"cards": ordered[:limit], "total": len(ordered)}
