"""Local cron gate and standalone, script-free HTML edition."""

import argparse
import json
import os
import sys
from html import escape
from pathlib import Path

if __package__:
    from .engine import Store
else:
    from engine import Store


def render(page):
    parts = [
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer"><title>Argos Feed</title>
<style>body{margin:0;background:#f5f2eb;color:#183a34;font:17px/1.5 system-ui}main{max-width:55rem;margin:auto;padding:clamp(18px,5vw,60px)}h1,h2{font:normal 2rem/1.09 Georgia,serif;margin:.4em 0}h1{font-size:clamp(3.4rem,9vw,6rem);letter-spacing:-.055em}small{font:600 .8rem monospace;letter-spacing:.09em;color:#a43c20;text-transform:uppercase}article{padding:1.6rem 0;border-top:1px solid #56746c;overflow-wrap:anywhere}a{color:inherit;text-decoration-thickness:1px;text-underline-offset:.12em}p{max-width:65ch}b{font-size:.87rem}footer{font-size:.8rem;border-top:3px solid;padding-top:1rem}</style><main><small>◉ &nbsp; The reading desk</small><h1>Argos Feed</h1>"""
    ]
    for i, x in enumerate(page["cards"], 1):
        meta = " / ".join(x["tags"] + [x.get("deadline", "")]).strip(" /")
        parts.append(
            f'<article><small>{i:02} &nbsp; {escape(meta)}</small><h2><a href="{escape(x["url"])}" rel="noreferrer noopener">{escape(x["title"])} ↗</a></h2><p>{escape(x.get("summary", ""))}</p><b>{escape(x.get("action", ""))}</b></article>'
        )
    parts.append(
        f"<footer>{len(page['cards'])} of {page['total']} · Local edition</footer></main></html>"
    )
    return "".join(parts)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--state", type=Path)
    p.add_argument("--focus", action="append", default=[])
    p.add_argument("mode", choices=["gate", "queue", "html", "feed"])
    args = p.parse_args()
    os.umask(0o077)
    path = (
        args.state
        or Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
        / "plugin-data"
        / "argos-feed"
        / "cards.sqlite3"
    )
    path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    store = Store(path)
    if args.mode == "gate":
        raw = sys.stdin.buffer.read(524289)
        if len(raw) > 524288:
            raise ValueError("Input exceeds 512 KiB")
        page = store.apply("ingest", items=json.loads(raw), focus=args.focus)
        if not page["total"]:
            page = {"wakeAgent": False}
    else:
        page = store.apply(
            "queue" if args.mode == "queue" else "feed", focus=args.focus
        )
    print(render(page) if args.mode == "html" else json.dumps(page, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            "Argos Feed: input or storage error (" + type(exc).__name__ + ")",
            file=sys.stderr,
        )
        sys.exit(1)
