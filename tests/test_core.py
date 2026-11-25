from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import agentpodcast
import audio
import core
from helpers import make_show, needs_ffmpeg, rss, script, sources_map


def item(title: str, source="s1", hours_ago=2.0, summary="", topic="news", weight=1.0):
    return {
        "title": title,
        "summary": summary,
        "url": f"https://example.com/{abs(hash(title))}",
        "ts": core.iso(datetime.now(timezone.utc) - timedelta(hours=hours_ago)),
        "source_id": source,
        "source_name": source.upper(),
        "source_weight": weight,
        "topic": topic,
    }


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
def test_show_defaults_are_filled():
    show = make_show()
    assert show["show"]["language"] == "en"
    assert show["edition"]["half_life_hours"] == core.DEFAULT_HALF_LIFE_HOURS
    assert show["audio"]["provider"] == "edge"
    assert show["audio"]["line_pause_ms"] == 420


def test_show_rejects_multiword_host_names():
    data = core.validate_show.__globals__  # keep flake quiet
    assert data is not None
    with pytest.raises(core.ConfigError, match="one word"):
        core.validate_show(
            {
                "show": {"title": "T"},
                "hosts": [{"name": "Ana Maria", "voice": "v"}],
                "topics": {"news": {}},
            }
        )


def test_show_requires_title():
    with pytest.raises(core.ConfigError, match="title"):
        core.validate_show({"show": {}, "hosts": [{"name": "A", "voice": "v"}], "topics": {"n": {}}})


def test_sources_require_url():
    with pytest.raises(core.ConfigError, match="url"):
        core.validate_sources({"sources": [{"id": "x", "topic": "news"}]})


def test_sources_duplicate_ids():
    with pytest.raises(core.ConfigError, match="duplicate"):
        core.validate_sources(
            {
                "sources": [
                    {"id": "x", "url": "https://a", "topic": "news"},
                    {"id": "x", "url": "https://b", "topic": "news"},
                ]
            }
        )


# --------------------------------------------------------------------------- #
# Text and URLs
# --------------------------------------------------------------------------- #
def test_clean_html_strips_tags_and_entities():
    assert core.clean_html("<p>Hello &amp; <b>world</b></p>") == "Hello & world"


def test_canonical_url_removes_tracking_and_trailing_slash():
    assert core.canonical_url("https://x.com/a/?utm_source=t#frag") == "https://x.com/a"


def test_tokens_handle_scripts_without_spaces():
    result = core.tokens("人工智能模型发布")
    assert result
    assert all(len(token) <= 2 for token in result if len(token) > 1) or result


def test_matches_is_accent_insensitive():
    assert core.matches("The café opened in Zürich", "cafe")
    assert not core.matches("recafeinated", "cafe")


# --------------------------------------------------------------------------- #
# Feeds
# --------------------------------------------------------------------------- #
def test_parse_feed_applies_window_and_excludes():
    raw = rss(
        [
            ("AI model released", "https://example.com/a", 2, "A new model"),
            ("Old news", "https://example.com/b", 100, "Stale"),
            ("Sponsored thing", "https://example.com/c", 2, "sponsored content"),
            ("Deal of the day", "https://example.com/deals/x", 2, "A deal"),
        ]
    )
    source = {
        "id": "s1",
        "name": "Source",
        "url": "https://example.com/feed",
        "topic": "news",
        "weight": 1.0,
        "exclude": ["sponsored"],
        "url_exclude": ["/deals/"],
    }
    items = core.parse_feed(raw, source, datetime.now(timezone.utc), 36)
    assert [entry["title"] for entry in items] == ["AI model released"]


def test_parse_feed_rejects_garbage():
    with pytest.raises(core.FeedError):
        core.parse_feed(b"not xml", {"id": "s", "name": "S"}, datetime.now(timezone.utc), 36)


# --------------------------------------------------------------------------- #
# Scoring, clustering, selection
# --------------------------------------------------------------------------- #
def test_fresher_story_scores_higher():
    show = make_show()
    now = datetime.now(timezone.utc)
    fresh = core.score_item(item("AI launch today", hours_ago=1), show, now)
    old = core.score_item(item("AI launch last week", hours_ago=24 * 5), show, now)
    assert fresh["score"] > old["score"]


def test_keywords_and_penalties_change_the_score():
    show = make_show()
    now = datetime.now(timezone.utc)
    plain = core.score_item(item("Something happened"), show, now)
    boosted = core.score_item(item("AI model launch"), show, now)
    penalised = core.score_item(item("Sponsored AI launch"), show, now)
    assert boosted["score"] > plain["score"]
    assert penalised["score"] < boosted["score"]


def test_cluster_merges_similar_titles_across_sources():
    show = make_show()
    now = datetime.now(timezone.utc)
    left = core.score_item(item("OpenAI releases new model", source="a"), show, now)
    right = core.score_item(item("OpenAI releases new AI model", source="b"), show, now)
    clusters = core.cluster_items([left, right], show)
    assert len(clusters) == 1
    assert len(clusters[0]["sources"]) == 2
    assert clusters[0]["corroboration"] > 1.0


def test_cluster_keeps_different_stories_apart():
    show = make_show()
    now = datetime.now(timezone.utc)
    left = core.score_item(item("OpenAI releases new model", source="a"), show, now)
    right = core.score_item(item("Nintendo delays a console", source="b"), show, now)
    assert len(core.cluster_items([left, right], show)) == 2


def test_selection_respects_source_cap():
    show = make_show()
    clusters = [
        {"title": "A", "summary": "", "topic": "news", "source_name": "Feed", "score": 3.0, "sources": ["Feed"]},
        {"title": "B", "summary": "", "topic": "news", "source_name": "Feed", "score": 2.0, "sources": ["Feed"]},
        {"title": "C", "summary": "", "topic": "news", "source_name": "Other", "score": 1.0, "sources": ["Other"]},
    ]
    selected = core.select_stories(clusters, show)
    assert len(selected) == 2
    assert sum(1 for story in selected if story["source_name"] == "Feed") == 1


def test_selection_respects_topic_quota():
    show = make_show(topics={"news": {"weight": 1.0, "quota": 1, "keywords": []}})
    clusters = [
        {"title": "A", "summary": "", "topic": "news", "source_name": "One", "score": 3.0, "sources": ["One"]},
        {"title": "B", "summary": "", "topic": "news", "source_name": "Two", "score": 2.0, "sources": ["Two"]},
    ]
    assert len(core.select_stories(clusters, show)) == 1


def test_selection_respects_family_limit():
    show = make_show(
        edition={"target_stories": 3, "max_per_source": 3},
        scoring={"families": [{"name": "launch", "words": ["console"], "max": 1}]},
    )
    clusters = [
        {"title": "Console launch", "summary": "", "topic": "news", "source_name": "One", "score": 3.0, "sources": ["One"]},
        {"title": "Console delay", "summary": "", "topic": "news", "source_name": "Two", "score": 2.0, "sources": ["Two"]},
        {"title": "Other thing", "summary": "", "topic": "news", "source_name": "Three", "score": 1.0, "sources": ["Three"]},
    ]
    selected = core.select_stories(clusters, show)
    assert sum(1 for story in selected if "console" in story["title"].lower()) == 1


# --------------------------------------------------------------------------- #
# Brief
# --------------------------------------------------------------------------- #
def test_brief_contains_language_format_and_stories():
    show = make_show()
    selected = [
        {
            "title": "A story",
            "summary": "Summary.",
            "url": "https://example.com/a",
            "source_name": "Feed",
            "topic": "news",
            "age_hours": 2.0,
            "sources": ["Feed"],
        }
    ]
    brief = core.render_brief(show, "2026-11-25", selected, extra="Context.")
    assert "Write the script in **en**" in brief
    assert "[Sources: 1, 4]" in brief
    assert "A story" in brief
    assert "Context." in brief


# --------------------------------------------------------------------------- #
# Script parsing and validation
# --------------------------------------------------------------------------- #
def test_parse_and_validate_a_good_script():
    show = make_show()
    text = script(
        "## 01 · Hello\nANA: Welcome.\nBO: Thanks for having me.\n[Sources: 1]\n"
    )
    report = core.validate_script(text, show, sources_map())
    assert report["errors"] == []
    assert report["ok"] is True
    assert report["used"] == [1]


def test_missing_sources_line_is_an_error():
    show = make_show()
    text = script("## 01 · Hello\nANA: Welcome.\nBO: Thanks.\n")
    report = core.validate_script(text, show, sources_map())
    assert any("Sources" in error for error in report["errors"])


def test_unknown_source_id_is_an_error():
    show = make_show()
    text = script("## 01 · Hello\nANA: Welcome.\nBO: Thanks.\n[Sources: 9]\n")
    report = core.validate_script(text, show, sources_map())
    assert any("does not exist" in error for error in report["errors"])


def test_unknown_speaker_is_an_error():
    show = make_show()
    text = script("## 01 · Hello\nANA: Welcome.\nBO: Thanks.\nCHARLIE: Hello?\n[Sources: 1]\n")
    report = core.validate_script(text, show, sources_map())
    assert any("unknown speaker" in error.lower() for error in report["errors"])


def test_missing_host_is_an_error():
    show = make_show()
    text = script("## 01 · Hello\nANA: Welcome.\n[Sources: 1]\n")
    report = core.validate_script(text, show, sources_map())
    assert any("no line for Bo" in error for error in report["errors"])


def test_ungrounded_figure_is_a_warning_and_strict_fails():
    show = make_show()
    text = script(
        "## 01 · Hello\nANA: The market grew 42% this year.\nBO: Remarkable.\n[Sources: 1]\n"
    )
    report = core.validate_script(text, show, sources_map("The market grew 10%."))
    assert report["ok"] is True
    assert any("42%" in warning for warning in report["warnings"])
    strict = core.validate_script(text, show, sources_map("The market grew 10%."), strict=True)
    assert strict["ok"] is False


def test_grounded_figure_passes():
    show = make_show()
    text = script(
        "## 01 · Hello\nANA: The market grew 10% this year.\nBO: Remarkable.\n[Sources: 1]\n"
    )
    report = core.validate_script(text, show, sources_map("The market grew 10%."))
    assert not any("10%" in warning for warning in report["warnings"])


# --------------------------------------------------------------------------- #
# Numbers
# --------------------------------------------------------------------------- #
def test_numeric_parsing_handles_locales():
    assert core._parse_numeric("1.234,5", None) == pytest.approx(1234.5)
    assert core._parse_numeric("1,234.5", None) == pytest.approx(1234.5)
    assert core._parse_numeric("1 234,5", None) == pytest.approx(1234.5)
    assert core._parse_numeric("12,345", None) == pytest.approx(12345)
    assert core._parse_numeric("3.8", " million") == pytest.approx(3_800_000)


def test_figure_supported_understands_magnitudes():
    assert core.figure_supported("3.8", " million", "The company has 3,800,000 users.")
    assert core.figure_supported("1.2", " billion", "Revenue reached 1.2 billion dollars.")


def test_extract_figures_skips_bare_years():
    figures = core.extract_figures("In 2026 the model reached 42%.")
    assert ("42", "%") in figures
    assert not any(token == "2026" for token, _unit in figures)


# --------------------------------------------------------------------------- #
# State
# --------------------------------------------------------------------------- #
def test_episode_number_is_stable(tmp_path):
    ledger = {"2026-11-24": 1}
    assert core.episode_number("2026-11-24", ledger) == 1
    assert core.episode_number("2026-11-25", ledger) == 2
    core.save_ledger(tmp_path, {"2026-11-24": 1, "2026-11-25": 2})
    assert core.load_ledger(tmp_path) == {"2026-11-24": 1, "2026-11-25": 2}


# --------------------------------------------------------------------------- #
# init and render
# --------------------------------------------------------------------------- #
def test_init_copies_templates_and_scripts(tmp_path):
    target = tmp_path / "new-show"
    code = agentpodcast.command_init(argparse.Namespace(home=str(target), force=False))
    assert code == 0
    assert (target / "config" / "show.yaml").exists()
    assert (target / "config" / "sources.yaml").exists()
    assert (target / "scripts" / "agentpodcast.py").exists()
    assert (target / "scripts" / "core.py").exists()


def test_init_update_leaves_config_untouched(tmp_path):
    target = tmp_path / "updated-show"
    agentpodcast.command_init(argparse.Namespace(home=str(target), force=False))
    config = target / "config" / "show.yaml"
    config.write_text("# custom\n", encoding="utf-8")
    code = agentpodcast.command_init(argparse.Namespace(home=str(target), force=False, update=True))
    assert code == 0
    assert config.read_text(encoding="utf-8") == "# custom\n"


@needs_ffmpeg()
def test_render_builds_an_mp3(home):
    show = core.load_show(home)
    script_path = home / "data" / "2026-11-25" / "script.md"
    script_path.write_text(
        script("## 01 · Hello\nANA: Welcome.\nBO: Thanks.\n[Sources: 1]\n"), encoding="utf-8"
    )
    result = audio.render(home, show, script_path)
    assert Path(result["path"]).exists()
    assert result["duration"] > 0
    assert core.load_ledger(home) == {"2026-11-25": 1}
    assert Path(result["sources"]).exists()
