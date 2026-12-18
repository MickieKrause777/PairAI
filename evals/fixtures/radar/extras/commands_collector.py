"""The ki-radar subcommands."""

import json
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

PROFILE = Path.home() / ".ki-radar" / "profile.json"
DEFAULT_SOURCES = [
    "https://example.org/ai/feed.xml",
    "https://news.example.com/machine-learning/rss",
]


@dataclass(frozen=True)
class Item:
    title: str
    link: str
    published: str


def _parse_feed(text):
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    items = []
    for node in root.iter("item"):
        items.append(
            Item(
                title=(node.findtext("title") or "").strip(),
                link=(node.findtext("link") or "").strip(),
                published=(node.findtext("pubDate") or "").strip(),
            )
        )
    return items


def _collect(http, sources):
    with ThreadPoolExecutor(max_workers=8) as pool:
        feeds = list(pool.map(http.get, sources))
    seen, items = set(), []
    for feed in feeds:
        for item in _parse_feed(feed):
            if item.link not in seen:
                seen.add(item.link)
                items.append(item)
    return items


def run(args):
    try:
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 78
    items = _collect(args.http, profile.get("sources", DEFAULT_SOURCES))
    for item in sorted(items, key=lambda i: i.published, reverse=True)[:20]:
        print(f"- {item.title} ({item.link})")
    return 0


def first_run(args):
    PROFILE.parent.mkdir(parents=True, exist_ok=True)
    PROFILE.write_text(json.dumps({"sources": DEFAULT_SOURCES}), encoding="utf-8")
    return run(args)
