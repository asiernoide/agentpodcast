from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import pytest

import core


def show_data(**overrides):
    data = {
        "version": 1,
        "show": {
            "title": "Test Show",
            "language": "en",
            "target_words": 100,
            "style": "Plain language.",
        },
        "edition": {"window_hours": 36, "target_stories": 2, "max_per_source": 1},
        "hosts": [
            {"name": "Ana", "voice": "en-US-AriaNeural"},
            {"name": "Bo", "voice": "en-US-GuyNeural"},
        ],
        "topics": {"news": {"weight": 1.0, "quota": 2, "keywords": ["ai"]}},
        "scoring": {
            "impact_words": ["launch"],
            "penalties": [{"words": ["sponsored"], "factor": 0.1}],
            "vetoes": ["celebrity gossip"],
            "families": [],
        },
        "audio": {"provider": "edge"},
    }
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key].update(value)
        else:
            data[key] = value
    return data


def make_show(**overrides):
    return core.validate_show(show_data(**overrides))


def rss(items) -> bytes:
    now = datetime.now(timezone.utc)
    entries = []
    for title, link, hours_ago, summary in items:
        date = format_datetime(now - timedelta(hours=hours_ago), usegmt=True)
        entries.append(
            "<item>"
            f"<title>{title}</title>"
            f"<link>{link}</link>"
            f"<pubDate>{date}</pubDate>"
            f"<description>{summary}</description>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<rss version="2.0"><channel><title>Feed</title>'
        "<link>https://example.com</link><description>Feed</description>"
        + "".join(entries)
        + "</channel></rss>"
    ).encode("utf-8")


def script(body: str, subtitle: str = "Test title", edition: str = "2026-11-25") -> str:
    return f"---\nedition: {edition}\nsubtitle: {subtitle}\n---\n\n{body}"


def sources_map(summary: str = "The figure is 10%.", title: str = "A story"):
    return {1: {"title": title, "summary": summary, "url": "https://example.com/story"}}


def write_home(root: Path) -> Path:
    show_dir = root / "show"
    for name in ("config", "data", "output", "state", "cache", "scripts"):
        (show_dir / name).mkdir(parents=True, exist_ok=True)
    (show_dir / "config" / "show.yaml").write_text(
        "version: 1\n"
        "show:\n"
        "  title: Test Show\n"
        "  language: en\n"
        "  target_words: 100\n"
        "edition:\n"
        "  window_hours: 36\n"
        "  target_stories: 2\n"
        "  max_per_source: 1\n"
        "hosts:\n"
        "  - name: Ana\n"
        "    voice: en-US-AriaNeural\n"
        "  - name: Bo\n"
        "    voice: en-US-GuyNeural\n"
        "topics:\n"
        "  news:\n"
        "    weight: 1.0\n"
        "    quota: 2\n"
        "audio:\n"
        "  provider: command\n"
        '  command: ["ffmpeg", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2", '
        '"-ar", "24000", "{out}"]\n',
        encoding="utf-8",
    )
    (show_dir / "config" / "sources.yaml").write_text(
        "sources:\n"
        "  - id: example\n"
        "    name: Example\n"
        "    url: https://example.com/feed.xml\n"
        "    topic: news\n"
        "projects: []\n",
        encoding="utf-8",
    )
    edition = show_dir / "data" / "2026-11-25"
    edition.mkdir(parents=True, exist_ok=True)
    (edition / "selected.json").write_text(
        json.dumps(
            {
                "edition": "2026-11-25",
                "selected": [
                    {
                        "title": "A story",
                        "summary": "The figure is 10%.",
                        "url": "https://example.com/story",
                        "source_name": "Example",
                        "topic": "news",
                        "ts": core.iso(datetime.now(timezone.utc)),
                        "sources": ["Example"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return show_dir


def needs_ffmpeg():
    return pytest.mark.skipif(
        not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="ffmpeg not installed"
    )
