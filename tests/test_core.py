from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest

import agentpodcast
import audio
import core
from helpers import make_show, needs_ffmpeg, rss, script, sources_map, write_home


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
    assert show["edition"]["window"] == "since_last"
    # Unset, so that collection_window derives it from the window.
    assert show["edition"]["half_life_hours"] is None
    assert show["audio"]["provider"] == "edge"
    assert show["audio"]["line_pause_ms"] == 420


def test_show_rejects_multiword_host_names():
    with pytest.raises(core.ConfigError, match="one word"):
        core.validate_show(
            {
                "show": {"title": "T"},
                "hosts": [{"name": "Ana Maria", "voice": "v"}],
                "topics": {"news": {}},
            }
        )


def test_unicode_host_labels_preserve_configured_names():
    hosts = [{"name": name, "voice": "v"} for name in ("José", "李", "Weiß")]
    show = make_show(hosts=hosts)
    text = script("## 01 · Hello\nJOSÉ: Welcome.\n李: Hi.\nWEISS: Thanks.\n[Sources: 1]\n")
    _, blocks = core.parse_script(text, show["hosts"])
    assert [line["speaker"] for line in blocks[0]["lines"]] == ["José", "李", "Weiß"]
    assert not core.validate_script(text, show, sources_map())["errors"]


def test_dotless_i_host_accepts_name_and_label_from_brief():
    show = make_show(hosts=[{"name": "Aydın", "voice": "v"}])
    brief = core.render_brief(show, "2026-11-25", [])
    example = next(line for line in brief.splitlines() if line.endswith(": First line."))
    assert example == "AYDIN: First line."
    for label in ("Aydın", example.partition(":")[0]):
        text = script(f"## 01 · Hello\n{label}: Welcome.\n[Sources: 1]\n")
        _, blocks = core.parse_script(text, show["hosts"])
        assert blocks[0]["lines"] == [{"speaker": "Aydın", "text": "Welcome."}]
        assert not core.validate_script(text, show, sources_map())["errors"]


@pytest.mark.parametrize("names", [("Aydın", "Aydin"), ("Aydin", "Aydın")])
def test_host_names_must_not_share_a_capitalized_label(names):
    with pytest.raises(core.ConfigError, match="duplicate host name"):
        make_show(hosts=[{"name": name, "voice": "v"} for name in names])


def test_decomposed_script_label_matches_composed_host():
    show = make_show(hosts=[{"name": "José", "voice": "v"}])
    text = script("## 01 · Hello\nJOSE\u0301: Welcome.\n[Sources: 1]\n")
    _, blocks = core.parse_script(text, show["hosts"])
    assert blocks[0]["lines"] == [{"speaker": "José", "text": "Welcome."}]


def test_hosts_and_unknown_labels_accept_combining_marks():
    hosts = [{"name": name, "voice": "v"} for name in ("Jose\u0301", "प्रिया")]
    show = make_show(hosts=hosts)
    text = script("## 01 · Hello\nJOSÉ: Hi.\nप्रिया: Hello.\nसीमा: Bye.\n[Sources: 1]\n")
    _, blocks = core.parse_script(text, show["hosts"])
    assert [line["speaker"] for line in blocks[0]["lines"]] == ["José", "प्रिया"]
    assert blocks[0]["unknown"] == ["सीमा"]


@pytest.mark.parametrize("names", [("Weiß", "WEISS"), ("José", "JOSE\u0301")])
def test_unicode_host_names_must_be_distinct_after_casefolding(names):
    with pytest.raises(core.ConfigError, match="duplicate host name"):
        make_show(hosts=[{"name": name, "voice": "v"} for name in names])


@pytest.mark.parametrize("name", ["2Zoë", "_Zoë", "\u0301Zoë", "Zoë!", "李" * 25])
def test_unicode_host_names_still_require_a_short_label_starting_with_a_letter(name):
    with pytest.raises(core.ConfigError, match="one word"):
        make_show(hosts=[{"name": name, "voice": "v"}])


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
    assert core.canonical_url("https://x.com/a/?utm_source=t#frag", keep_fragment=True) == "https://x.com/a#frag"


@pytest.mark.parametrize("query", ["12345", "t=%E1", "q=a%20b&empty=&flag"])
def test_canonical_url_keeps_the_rest_of_the_query_as_written(query):
    url = f"https://x.com/story.php?{query}"
    assert core.canonical_url(url) == url
    assert core.canonical_url(f"{url}&utm_source=t") == url
    assert core.canonical_url(url.replace("?", "?fbclid=1&")) == url


def test_a_malformed_link_only_skips_its_own_entry():
    raw = rss([("Broken", "http://[bad/2", 1, "x"), ("Good", "https://example.com/a", 1, "x")])
    items = core.parse_feed(raw, {"id": "s", "name": "S"}, datetime.now(timezone.utc), 36)
    assert [item["title"] for item in items] == ["Good"]


def test_relative_links_are_resolved_against_the_feed_url():
    now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    links = {"Rooted": "/news/1", "Sibling": "2", "Absolute": "https://other.com/3", "Fragment": "#top"}
    raw = (
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        + "".join(
            f'<entry><title>{title}</title><link href="{link}"/><updated>2026-11-27T06:00:00Z</updated></entry>'
            for title, link in links.items()
        )
        + "</feed>"
    ).encode("utf-8")
    source = {"id": "s", "name": "S", "url": "https://example.com/blog/feed.xml"}
    assert {item["title"]: item["url"] for item in core.parse_feed(raw, source, now, 36)} == {
        "Rooted": "https://example.com/news/1",
        "Sibling": "https://example.com/blog/2",
        "Absolute": "https://other.com/3",
    }


def test_tokens_handle_scripts_without_spaces():
    result = core.tokens("人工智能模型发布")
    assert {"人工", "智能", "模型", "发布"} <= result


def test_headline_tokens_ignore_accents_and_stopwords():
    assert core.tokens("New Pokémon game delayed") == core.tokens("New Pokemon game delayed")
    assert core.tokens("New Poke\u0301mon game delayed") == core.tokens("New Pokemon game delayed")
    assert core.tokens("Compras nuevas más ofertas") == {"compras", "nuevas", "ofertas"}
    assert {"오늘의", "뉴스입니다"} <= core.tokens("오늘의 뉴스입니다")


def test_headline_memory_ignores_accented_stopwords():
    # Do not let an accented stop word enable bigrams for a short headline.
    assert core._article_tokens("más ofertas nuevas", "")[0] == set()


def test_word_count_handles_chinese_and_japanese():
    assert core.count_words("Wait — really?") == 2
    assert core.count_words("今日は人工知能のニュースです。") == 7  # 14 characters, punctuation excluded
    assert core.count_words("OpenAI发布了新模型") == 1 + 3  # one Latin word, 6 characters
    assert core.count_words("오늘의 뉴스입니다") == 2  # Korean is spaced like other languages


def test_sources_require_topic():
    with pytest.raises(core.ConfigError, match="topic"):
        core.validate_sources({"sources": [{"id": "x", "url": "https://a"}]})


def test_unknown_keys_are_reported():
    found = core.unknown_keys(
        {"show": {"title": "T", "tittle": "x"}, "hosts": [{"name": "A", "voice": "v", "pich": "1"}]},
        {"sources": [{"id": "x", "url": "u", "topic": "t", "wieght": 2}], "extra": 1},
    )
    assert found == [
        "show.yaml: `hosts.pich`",
        "show.yaml: `show.tittle`",
        "sources.yaml: `extra`",
        "sources.yaml: `sources.wieght`",
    ]


def test_unknown_keys_are_reported_below_the_first_level():
    scoring = {
        "penalties": [{"words": ["ad"], "factor": 0.1}, {"word": ["deal"], "factor": 0.2}],
        "families": [{"name": "ai", "words": ["ai"], "maximum": 1}],
    }
    topics = {"news": {"weight": 1, "quota": 2, "keywords": []}, "tech": {"keyword": ["chip"]}}
    assert core.unknown_keys({"topics": topics, "scoring": scoring}, {}) == [
        "show.yaml: `scoring.families.maximum`",
        "show.yaml: `scoring.penalties.word`",
        "show.yaml: `topics.tech.keyword`",
    ]


@pytest.mark.parametrize(
    "key, value",
    [("rate", "5%"), ("rate", "+5.5%"), ("rate", "fast"), ("pitch", "2Hz"), ("pitch", "+2")],
)
def test_edge_rate_and_pitch_need_the_form_edge_accepts(key, value):
    hosts = [{"name": "Ana", "voice": "v"}, {"name": "Bo", "voice": "v", key: value}]
    with pytest.raises(core.ConfigError, match=rf"hosts\[2\]\.{key}"):
        make_show(hosts=hosts)
    # The hosted providers read a rate without a sign, and a command gets neither.
    openai = make_show(hosts=hosts, audio={"provider": "openai"})
    assert openai["hosts"][1][key] == value


def test_edge_accepts_signed_or_empty_rate_and_pitch():
    host = {"name": "Ana", "voice": "v"}
    for rate, pitch in (("+5%", "-2Hz"), ("-10%", "+0Hz"), ("", "")):
        show = make_show(hosts=[{**host, "rate": rate, "pitch": pitch}])
        assert (show["hosts"][0]["rate"], show["hosts"][0]["pitch"]) == (rate, pitch)


def test_a_command_provider_needs_the_out_placeholder():
    with pytest.raises(core.ConfigError, match=r"audio\.command.*\{out\}"):
        make_show(audio={"provider": "command", "command": ["say", "{text}"]})


@pytest.mark.parametrize(
    "scoring, match",
    [
        ({"vetoes": "gossip"}, r"scoring\.vetoes"),
        ({"impact_words": "launch"}, r"scoring\.impact_words"),
        ({"penalties": [{"words": "deal", "factor": 0.2}]}, r"scoring\.penalties\[1\]\.words"),
        ({"families": [{"name": "f", "words": "console"}]}, r"scoring\.families\[1\]\.words"),
    ],
)
def test_word_lists_reject_a_bare_string(scoring, match):
    # A string must never be iterated into single characters (`s` matches "it's").
    with pytest.raises(core.ConfigError, match=match):
        make_show(scoring=scoring)


def test_source_word_lists_reject_a_bare_string():
    for key in ("exclude", "url_exclude"):
        with pytest.raises(core.ConfigError, match=rf"sources\[1\]\.{key}"):
            core.validate_sources(
                {"sources": [{"id": "x", "url": "https://a", "topic": "news", key: "sponsored"}]}
            )


def test_edition_and_flag_values_are_validated():
    with pytest.raises(core.ConfigError, match="half_life_hours"):
        make_show(edition={"half_life_hours": 0})
    source = {"id": "x", "url": "https://a", "topic": "news"}
    assert core.validate_sources({"sources": [{**source, "enabled": "false"}]})["sources"][0]["enabled"] is False
    with pytest.raises(core.ConfigError, match=r"sources\[1\]\.enabled"):
        core.validate_sources({"sources": [{**source, "enabled": "maybe"}]})


def test_latest_edition_is_the_last_collected_not_the_last_name(home):
    special = home / "data" / "special"
    special.mkdir()
    (special / "selected.json").write_text(
        json.dumps({"generated_at": "2026-11-01T07:00:00+00:00", "selected": []}), encoding="utf-8"
    )
    today = home / "data" / "2026-11-25" / "selected.json"
    payload = json.loads(today.read_text(encoding="utf-8"))
    today.write_text(json.dumps({**payload, "generated_at": "2026-11-25T07:00:00+00:00"}), encoding="utf-8")
    assert agentpodcast.latest_edition(home) == "2026-11-25"


def test_replacements_must_be_a_mapping():
    with pytest.raises(core.ConfigError, match="replacements"):
        make_show(audio={"provider": "edge", "replacements": ["API"]})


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
            ("Event next week", "https://example.com/e", -168, "Misdated"),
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
    # A date far in the future is not trusted, and with no other date the item is dropped.
    assert [entry["title"] for entry in items] == ["AI model released"]


def release_notes():
    """A changelog that publishes every entry on one page and tells them apart by anchor."""
    return rss(
        [
            ("December 23, 2026", "https://example.com/notes?utm_source=rss#December_23_2026", 2, "New regions"),
            ("December 22, 2026", "https://example.com/notes?utm_source=rss#December_22_2026", 26, "Bug fixes"),
            ("November 01, 2026", "https://example.com/notes?utm_source=rss#November_01_2026", 900, "Old"),
        ]
    )


NOTES = {"id": "notes", "name": "Notes", "url": "https://example.com/feed", "topic": "news"}


def test_entries_that_differ_only_in_the_fragment_are_all_kept():
    items = core.parse_feed(release_notes(), NOTES, datetime.now(timezone.utc), 36)
    assert [entry["url"] for entry in items] == [
        "https://example.com/notes#December_23_2026",
        "https://example.com/notes#December_22_2026",
    ]


def test_a_fragment_is_kept_when_only_one_entry_is_in_the_window():
    # The older entries still show that the page holds several, so the link stays the same.
    items = core.parse_feed(release_notes(), NOTES, datetime.now(timezone.utc), 10)
    assert [entry["url"] for entry in items] == ["https://example.com/notes#December_23_2026"]


def test_relative_links_keep_the_fragment_that_tells_entries_apart():
    raw = rss([("Version 2", "/notes#v2", 2, "New"), ("Version 1", "/notes#v1", 3, "Old")])
    items = core.parse_feed(raw, NOTES, datetime.now(timezone.utc), 36)
    assert [entry["url"] for entry in items] == ["https://example.com/notes#v2", "https://example.com/notes#v1"]


def test_a_tracking_fragment_does_not_duplicate_an_article():
    raw = rss(
        [
            ("A story", "https://example.com/a", 2, "x"),
            ("A story", "https://example.com/a#xtor=RSS-1", 2, "x"),
            ("A  STORY", "https://example.com/a#comments", 2, "x"),
            ("Another", "https://example.com/b#xtor=RSS-1", 2, "y"),
        ]
    )
    items = core.parse_feed(raw, NOTES, datetime.now(timezone.utc), 36)
    assert [entry["url"] for entry in items] == ["https://example.com/a", "https://example.com/b"]


def test_citing_one_entry_of_a_page_does_not_hide_the_others():
    first, second = core.parse_feed(release_notes(), NOTES, datetime.now(timezone.utc), 36)
    history = [{"edition": "2026-11-25", "number": 1, "stories": [{"articles": [second]}]}]
    kept, dropped = core.drop_covered([first, second], history)
    assert [entry["title"] for entry in kept] == ["December 23, 2026"]
    assert [entry["title"] for entry in dropped] == ["December 22, 2026"]


def test_parse_feed_strips_google_news_publisher_suffix():
    now = datetime.now(timezone.utc)
    date = format_datetime(now, usegmt=True)
    raw = (
        '<?xml version="1.0"?><rss version="2.0"><channel><title>Feed</title>'
        '<item><title>La inflación baja al 2,8% en noviembre - Europa Press</title>'
        f'<link>https://example.com/inflation</link><pubDate>{date}</pubDate>'
        '<source url="https://europapress.es">Europa Press</source>'
        '<description>El IPC se modera.</description></item>'
        '<item><title>El paro registrado sube en 20.000 personas - Europa Press</title>'
        f'<link>https://example.com/unemployment</link><pubDate>{date}</pubDate>'
        '<source url="https://europapress.es">Europa Press</source>'
        '<description>El desempleo crece.</description></item>'
        '<item><title>A normal headline - Europa Press</title>'
        f'<link>https://example.com/normal</link><pubDate>{date}</pubDate>'
        '</item></channel></rss>'
    ).encode()
    items = core.parse_feed(raw, {"id": "s", "name": "S"}, now, 36)

    assert [entry["title"] for entry in items] == [
        "La inflación baja al 2,8% en noviembre",
        "El paro registrado sube en 20.000 personas",
        "A normal headline - Europa Press",
    ]
    assert not core._same_story(
        [core._article_tokens(items[0]["title"], items[0]["summary"])],
        [core._article_tokens(items[1]["title"], items[1]["summary"])],
    )


def test_entries_without_a_feed_date_use_fallbacks_or_are_dropped():
    now = datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc)
    entries = [
        ("Dated in the URL", "https://example.com/2026/11/26/story", ""),
        ("ISO date in dc:date", "https://example.com/iso", "<dc:date>2026-11-27T06:00Z</dc:date>"),
        ("Old date in the URL", "https://example.com/2026-10-01/old", ""),
        ("No date at all", "https://example.com/evergreen", ""),
        ("Month only in the URL", "https://example.com/2026/11/vague", ""),
    ]
    raw = (
        '<?xml version="1.0"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>'
        + "".join(f"<item><title>{t}</title><link>{u}</link>{extra}</item>" for t, u, extra in entries)
        + "</channel></rss>"
    ).encode("utf-8")
    items = core.parse_feed(raw, {"id": "s", "name": "S"}, now, 36)
    assert {entry["title"]: entry["ts"] for entry in items} == {
        "Dated in the URL": "2026-11-26T12:00:00+00:00",
        "ISO date in dc:date": "2026-11-27T06:00:00+00:00",
    }
    # An ISO string feedparser left unparsed is read by the engine itself.
    assert core.parse_date({"published": "2026-11-27T06:00:00Z"}) == datetime(2026, 11, 27, 6, tzinfo=timezone.utc)
    # A URL dated today in an earlier time zone is never later than now.
    assert core.date_from_url("https://example.com/2026/11/28/x", now) == now


def test_exclude_matches_whole_words():
    raw = rss([("Apple made a new phone", "https://example.com/a", 1, "Hardware")])
    source = {"id": "s1", "name": "S", "exclude": ["ad"]}
    assert len(core.parse_feed(raw, source, datetime.now(timezone.utc), 36)) == 1


@pytest.mark.parametrize(
    "title, link",
    [
        ("v0.40.19-rc0", ""),
        ("v2.0.0-rc.1", ""),
        ("1.0rc1", ""),
        ("Beta 2", ""),
        ("v3.1.0-alpha", ""),
        ("Nightly build", ""),
        ("v4 pre-release", ""),
        # The release name drops the suffix; only the tag says it is a release candidate.
        ("v0.40.20", "https://github.com/ollama/ollama/releases/tag/v0.40.20-rc0"),
    ],
)
def test_prereleases_are_detected(title, link):
    assert core.is_prerelease(title, link)


@pytest.mark.parametrize(
    "title, link",
    [
        ("v0.40.19", "https://github.com/ollama/ollama/releases/tag/v0.40.19"),
        ("b12846", "https://github.com/ggml-org/llama.cpp/releases/tag/b12846"),
        ("Search and alphabet fixes", ""),
        ("Source release 2.0", ""),
    ],
)
def test_stable_releases_are_kept(title, link):
    assert not core.is_prerelease(title, link)


def test_github_releases_skip_prereleases_by_tag_and_title():
    now = datetime.now(timezone.utc)
    updated = (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    releases = [("v0.40.20", "v0.40.20-rc0"), ("v0.40.19", "v0.40.19"), ("v0.40.19-rc0", "v0.40.19-rc0")]
    raw = (
        '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
        + "".join(
            f'<entry><title>{title}</title><updated>{updated}</updated>'
            f'<link rel="alternate" href="https://github.com/o/r/releases/tag/{tag}"/></entry>'
            for title, tag in releases
        )
        + "</feed>"
    ).encode("utf-8")
    project = {"id": "r", "name": "R", "repo": "o/r", "topic": "news"}
    assert [entry["title"] for entry in core.parse_github_releases(raw, project, now, 36)] == ["R: v0.40.19"]
    project["stable_only"] = False
    assert len(core.parse_github_releases(raw, project, now, 36)) == 3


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


def test_penalty_rule_applies_once_however_many_words_match():
    scoring = {
        "penalties": [
            {"words": ["deal", "discount", "coupon", "best"], "factor": 0.2},
            {"words": ["sponsored"], "factor": 0.5},
        ]
    }
    factor, hits = core.penalty_factor(
        "Best deal: discount on a sponsored X", scoring
    )
    # Each matching rule multiplies once, not once per matching word.
    assert factor == pytest.approx(0.2 * 0.5)
    assert hits == ["best", "deal", "discount", "sponsored"]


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


def test_selection_never_exceeds_target():
    show = make_show(
        edition={"target_stories": 3, "max_per_source": 10},
        topics={"news": {"weight": 1.0, "quota": 5}, "tech": {"weight": 0.8, "quota": 5}},
    )
    clusters = [
        {"title": f"T{i}", "summary": "", "topic": topic, "source_name": f"S{i}", "score": 10.0 - i, "sources": []}
        for i, topic in enumerate(["news"] * 5 + ["tech"] * 5)
    ]
    selected = core.select_stories(clusters, show)
    assert [story["title"] for story in selected] == ["T0", "T1", "T2"]


def test_source_cap_counts_feeds_by_id():
    show = make_show(edition={"target_stories": 3, "max_per_source": 1})
    clusters = [
        {"title": "A", "summary": "", "topic": "news", "source_id": "a", "source_name": "Same", "score": 2.0},
        {"title": "B", "summary": "", "topic": "news", "source_id": "b", "source_name": "Same", "score": 1.0},
    ]
    assert len(core.select_stories(clusters, show)) == 2


def test_selection_respects_topic_quota():
    show = make_show(topics={"news": {"weight": 1.0, "quota": 1, "keywords": []}})
    clusters = [
        {"title": "A", "summary": "", "topic": "news", "source_name": "One", "score": 3.0, "sources": ["One"]},
        {"title": "B", "summary": "", "topic": "news", "source_name": "Two", "score": 2.0, "sources": ["Two"]},
    ]
    assert len(core.select_stories(clusters, show)) == 1


def test_fresh_init_fills_target_with_one_topic(tmp_path):
    target = tmp_path / "tech-show"
    agentpodcast.command_init(argparse.Namespace(home=str(target), force=False))
    show = core.load_show(target)
    wanted = show["edition"]["target_stories"]
    clusters = [
        {"title": f"T{i}", "summary": "", "topic": "tech", "source_id": f"s{i}",
         "source_name": f"S{i}", "score": 10.0 - i, "sources": []}
        for i in range(wanted * 3)
    ]
    assert len(core.select_stories(clusters, show)) == wanted
    assert "release" not in show["topics"]["tech"]["keywords"]


def test_quota_hint_names_the_full_topic():
    show = make_show(
        edition={"target_stories": 4, "max_per_source": 10},
        topics={"tech": {"weight": 1.0, "quota": 2}},
    )
    clusters = [
        {"title": f"T{i}", "summary": "", "topic": "tech", "source_name": f"S{i}", "score": 5.0 - i, "sources": []}
        for i in range(5)
    ]
    skips = core.Counter()
    selected = core.select_stories(clusters, show, skips)
    assert len(selected) == 2
    hint = core.quota_hint(selected, show, skips)
    assert "2 of 4 stories" in hint
    assert "tech (quota 2, 3 more skipped)" in hint


def test_no_quota_hint_when_target_is_reached():
    show = make_show(
        edition={"target_stories": 2, "max_per_source": 10},
        topics={"tech": {"weight": 1.0, "quota": 2}},
    )
    clusters = [
        {"title": f"T{i}", "summary": "", "topic": "tech", "source_name": f"S{i}", "score": 5.0 - i, "sources": []}
        for i in range(5)
    ]
    skips = core.Counter()
    selected = core.select_stories(clusters, show, skips)
    assert core.quota_hint(selected, show, skips) == ""


def test_topic_without_quota_follows_target_override():
    show = core.validate_show(
        {
            "show": {"title": "Test"},
            "hosts": [{"name": "A", "voice": "v"}],
            "edition": {"target_stories": 8, "max_per_source": 20},
            "topics": {"news": {"weight": 1.0}},
        }
    )
    show["edition"]["target_stories"] = 12
    clusters = [
        {"title": f"T{i}", "summary": "", "topic": "news", "source_name": f"S{i}", "score": 20.0 - i, "sources": []}
        for i in range(15)
    ]
    skips = core.Counter()
    selected = core.select_stories(clusters, show, skips)
    assert len(selected) == 12
    assert not skips


def test_collect_rejects_nonpositive_target_and_hours(tmp_path):
    import argparse
    import agentpodcast as cli
    from helpers import write_home

    home = write_home(tmp_path)
    for target, hours in [(0, None), (-2, None), (None, 0.0), (None, -5.0)]:
        args = argparse.Namespace(home=str(home), target=target, hours=hours, date=None, force=False)
        with pytest.raises(core.ConfigError):
            cli.command_collect(args)


def test_interrupted_to_wav_does_not_leave_partial_target(tmp_path, monkeypatch):
    import audio

    source = tmp_path / "line.mp3"
    target = tmp_path / "line.wav"
    source.write_bytes(b"mp3")

    monkeypatch.setattr(audio, "require", lambda name: name)

    def interrupted_run(cmd):
        Path(cmd[-1]).write_bytes(b"partial")
        raise audio.AudioError("ffmpeg interrupted")

    monkeypatch.setattr(audio, "run", interrupted_run)
    with pytest.raises(audio.AudioError):
        audio.to_wav(source, target)

    assert not target.exists()
    assert not list(tmp_path.glob(".*.tmp.wav"))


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


def test_clustered_coverage_is_in_the_brief_and_the_figure_check():
    show = make_show()
    head = {"title": "Court rules on merger", "summary": "The court ruled.", "url": "https://a/1",
            "source_name": "Alpha", "ts": "2026-11-26T08:00:00+00:00"}
    update = {"title": "Merger blocked, fine set", "summary": "A fine of 40 million.", "url": "https://b/2",
              "source_name": "Beta", "ts": "2026-11-27T06:00:00+00:00"}
    story = {**head, "topic": "news", "sources": ["Alpha", "Beta"], "items": [head, update]}
    brief = core.render_brief(show, "2026-11-27", [story])
    assert "Other coverage of this story, newest first" in brief
    assert "Beta (2026-11-27T06:00:00+00:00): Merger blocked, fine set" in brief
    assert "The newest article is from Beta" in brief
    text = script("## 01 · Merger\nANA: The fine is 40 million.\nBO: Big.\n[Sources: 1]\n")
    report = core.validate_script(text, show, {1: story})
    assert not any("40" in warning for warning in report["warnings"])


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


def test_script_without_blocks_is_an_error():
    report = core.validate_script(script("ANA: Hello.\n"), make_show(), sources_map())
    assert any("no blocks" in error for error in report["errors"])


def test_unknown_source_id_is_an_error():
    show = make_show()
    text = script("## 01 · Hello\nANA: Welcome.\nBO: Thanks.\n[Sources: 9]\n")
    report = core.validate_script(text, show, sources_map())
    assert any("does not exist" in error for error in report["errors"])


def test_source_ranges_expand_and_junk_is_an_error():
    show = make_show()
    _, blocks = core.parse_script(
        "## 01 · A\nANA: a\n[Sources: 1-3, 5]\n[Sources: 2 – 4]\n", show["hosts"]
    )
    assert blocks[0]["sources"] == [1, 2, 3, 5, 4]
    text = script("## 01 · Hello\nANA: Welcome.\nBO: Thanks.\n[Sources: 1 and 4-2]\n")
    report = core.validate_script(text, show, sources_map())
    assert any("`and`, `4-2`" in error for error in report["errors"])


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


def test_three_lines_in_a_row_is_a_warning():
    show = make_show()
    text = script("## 01 · Hello\nANA: One.\nANA: Two.\nANA: Three.\nBO: Four.\n[Sources: -]\n")
    report = core.validate_script(text, show, sources_map())
    assert any("in a row" in warning for warning in report["warnings"])
    two = script("## 01 · Hello\nANA: One.\nANA: Two.\nBO: Three.\n[Sources: -]\n")
    assert not any("in a row" in w for w in core.validate_script(two, show, sources_map())["warnings"])


def test_single_host_has_no_alternation_check():
    show = make_show(hosts=[{"name": "Ana", "voice": "v"}])
    text = script("## 01 · Solo\nANA: One.\nANA: Two.\nANA: Three.\nANA: Four.\n[Sources: -]\n")
    report = core.validate_script(text, show, sources_map())
    assert not any("in a row" in warning for warning in report["warnings"])


def test_only_the_opening_date_of_the_episode_is_not_a_figure():
    def figures(first, second="Fine.", edition="2026-11-25"):
        text = f"## 01 · A\nANA: {first}\nBO: Yes.\n[Sources: -]\n\n## 02 · B\nANA: {second}\nBO: Yes.\n[Sources: 1]\n"
        report = core.validate_script(script(text, edition=edition), make_show(), sources_map())
        return [warning.split("`")[1] for warning in report["warnings"] if "figure" in warning]

    assert figures("Wednesday, 25 November.") == figures("Miércoles, 25 de noviembre.") == []
    assert figures("It is 25 November, and 25 ships sank.") == ["25"]
    assert figures("It is 26 November.") == ["26"]
    assert figures("Prices rose 25%.") == ["25%"]
    assert figures("Hello.", "It opens on 25 November.") == ["25"]
    assert figures("It is 25 November.", edition="special") == ["25"]


def test_figure_inside_another_number_is_not_support():
    show = make_show()
    text = script("## 01 · Hello\nANA: It grew 10% this year.\nBO: Wow.\n[Sources: 1]\n")
    report = core.validate_script(text, show, sources_map("Founded in 2010, it grew 10.5 times."))
    assert any("10%" in warning for warning in report["warnings"])


def test_spaced_m_is_not_million():
    assert core.extract_figures("The wall is 25 m wide") == [("25", None)]
    assert core.extract_figures("It raised $25m") == [("25", "m")]


def test_script_edition_falls_back_to_its_folder(tmp_path):
    data = tmp_path / "data"
    (data / "2026-11-24").mkdir(parents=True)
    (data / "2026-11-24" / "selected.json").write_text("{}", encoding="utf-8")
    assert core.script_edition({"edition": "2026-11-20"}, data / "x.md", data) == "2026-11-20"
    assert core.script_edition({}, data / "2026-11-24" / "script.md", data) == "2026-11-24"
    assert core.script_edition({}, tmp_path / "script.md", data) is None


@pytest.mark.parametrize("bad", ["/tmp/evil", "../../evil", "..", "a/b", "2026.11.25", ""])
def test_edition_cannot_be_a_path(tmp_path, bad):
    with pytest.raises(core.ConfigError, match="not valid"):
        core.check_edition(bad)
    if bad:
        with pytest.raises(core.ConfigError, match="not valid"):
            core.script_edition({"edition": bad}, tmp_path / "script.md", tmp_path / "data")


def test_edition_accepts_dates_and_slugs():
    assert core.check_edition("2026-11-25") == "2026-11-25"
    assert core.check_edition("weekly_48") == "weekly_48"


def test_render_refuses_an_edition_outside_the_show(home):
    path = home / "evil.md"
    path.write_text(script("## 01 · Hi\nANA: One.\nBO: Two.\n[Sources: -]\n", edition="../../evil"), encoding="utf-8")
    with pytest.raises(core.ConfigError, match="not valid"):
        audio.render(home, core.load_show(home), path)
    assert not (home.parent.parent / "evil").exists()


def test_undeclared_topic_competes_for_the_global_slots():
    show = make_show(edition={"target_stories": 3, "max_per_source": 3})
    clusters = [
        {"title": f"T{i}", "summary": "", "topic": "undeclared", "source_id": "s", "source_name": "S", "score": 3.0 - i}
        for i in range(5)
    ]
    selected = core.select_stories(clusters, show)
    assert [story["title"] for story in selected] == ["T0", "T1", "T2"]
    item_ = core.score_item(
        {"title": "x", "url": "u", "ts": None, "source_weight": 1.0, "topic": "undeclared"},
        show,
        datetime.now(timezone.utc),
    )
    assert item_["score"] == pytest.approx(0.5 * core.DEFAULT_UNDATED_PENALTY)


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
    assert core._parse_numeric("1,500,000", None) == pytest.approx(1_500_000)
    assert core._parse_numeric("1.500.000", None) == pytest.approx(1_500_000)
    assert core._parse_numeric("3.8", " million") == pytest.approx(3_800_000)


def test_figure_supported_understands_magnitudes():
    assert core.figure_supported("3.8", " million", "The company has 3,800,000 users.")
    assert core.figure_supported("1.2", " billion", "Revenue reached 1.2 billion dollars.")
    assert core.figure_supported("57", " billion", "The company is worth $57B.")
    assert core.figure_supported("4", " trillion", "Market cap hit 4tn and $4T.")
    # Conversions work in both directions.
    assert core.figure_supported("1,500,000", None, "It raised 1.5 million.")
    assert core.figure_supported("10", " percent", "Sales grew 10%.")


def test_figure_supported_compares_units():
    assert not core.figure_supported("10", "%", "A 10 billion deal.")
    assert not core.figure_supported("5000", None, "It hired 5 people.")
    assert not core.figure_supported("5", " million", "It hired 5 people.")
    assert not core.figure_supported("1.5", " trillion", "It raised $1.5 million.")
    assert not core.figure_supported("57", " millones", "It is worth $57 billion.")
    assert not core.figure_supported("57", " billones", "It is worth $57 billion.")
    assert not core.figure_supported("57", " Billionen", "It is worth $57 billion.")
    # A plain number may carry its unit in words the check does not parse.
    assert core.figure_supported("10", None, "Sales grew 10%.")


def test_figure_supported_reads_multilingual_units():
    assert core.figure_supported("57.000", " millones", "It is worth $57 billion.")
    assert core.figure_supported("57.000", " millones", "Es kostet 57 Milliarden Euro.")
    assert core.figure_supported("57", " mil millones", "It is worth $57 billion.")
    assert core.figure_supported("57", " milliards", "It is worth $57 billion.")
    assert core.figure_supported("57", " miliardi", "It is worth $57 billion.")
    assert core.figure_supported("10", " por ciento", "Sales grew 10%.")
    assert core.figure_supported("10", " Prozent", "Sales grew 10%.")
    assert core.figure_supported("57", " billones", "It is worth $57 trillion.")


def test_a_scale_word_means_its_own_language():
    # English billion is 10^9; French and German billion are 10^12.
    assert core.figure_supported("1", " Billion", "Das Projekt kostet 1.000 Milliarden Euro.", language="de")
    assert not core.figure_supported("1", " Billion", "It is worth $1 billion.", language="de")
    assert not core.figure_supported("1", " Billion", "It is worth $1 trillion.", language="en")
    assert core.figure_supported("1", " billion", "It is worth $1 billion.", language="en")
    # An unambiguous word from another language is still read in the script.
    assert core.figure_supported("57", " Milliarden", "It is worth $57 billion.", language="en")
    assert core.figure_supported("1", " Milliarde", "It is worth 1 billion dollars.", language="de")
    # Brazilian and European Portuguese have different words for 10^12.
    assert core.figure_supported("57", " trilhões", "It is worth $57 trillion.", language="pt")
    assert core.figure_supported("57", " biliões", "It is worth $57 trillion.", language="pt-PT")
    assert not core.figure_supported("57", " trilhões", "It is worth $57 billion.", language="pt")


@pytest.mark.parametrize(
    ("language", "wrong", "right"),
    [
        ("es", " billones", " mil millones"),
        ("fr", " billions", " milliards"),
        ("de", " Billionen", " Milliarden"),
        ("it", " mila miliardi", " miliardi"),
        ("pt", " trilhões", " bilhões"),
        ("pt-PT", " biliões", " mil milhões"),
    ],
)
def test_english_billion_translated_as_ten_to_the_twelfth_is_not_supported(language, wrong, right):
    cited = "The company is worth $57 billion."
    assert not core.figure_supported("57", wrong, cited, language=language)
    assert core.figure_supported("57", right, cited, language=language)


def test_billion_in_cited_text_is_always_the_english_one():
    # The language of the source is unknown. Missing a wrong translation is worse than
    # a warning on a German or French source that says "1 Billion" in the singular.
    assert not core.figure_supported("1", " Billion", "Es kostet 1 Billion Euro.", language="de")
    assert core.figure_supported("2", " Billionen", "Es kostet 2 Billionen Euro.", language="de")
    assert core.figure_supported("2", " billions", "Cela coûte 2 billions d'euros.", language="fr")


def test_check_warns_about_a_mistranslated_billion():
    text = script("## 01 · Hello\nANA: Die Firma ist 57 Billionen Dollar wert.\nBO: Ja.\n[Sources: 1]\n")
    report = core.validate_script(text, make_show(show={"language": "de"}), sources_map("It is worth $57 billion."))
    assert any("57 Billionen" in warning for warning in report["warnings"])


def test_the_script_language_decides_the_scale():
    text = script("## 01 · Hello\nANA: Das Projekt kostet 1 Billion Euro.\nBO: Ja.\n[Sources: 1]\n")
    report = core.validate_script(text, make_show(show={"language": "de"}), sources_map("Es kostet 1.000 Milliarden Euro."))
    assert not [warning for warning in report["warnings"] if "figure" in warning]


def test_extract_figures_skips_bare_years():
    figures = core.extract_figures("In 2026 the model reached 42%.")
    assert ("42", "%") in figures
    assert not any(token == "2026" for token, _unit in figures)


def test_extract_figures_reads_trillion_and_short_scales():
    assert ("4", " trillion") in core.extract_figures("It costs $4 trillion.")
    assert ("57", "B") in core.extract_figures("worth $57B")
    assert ("2", "tn") in core.extract_figures("worth 2tn")


def test_lowercase_t_is_not_trillion():
    assert core.extract_figures("It carried 40t of steel.") == [("40", None)]
    assert core.figure_supported("40", None, "a load of 40 tonnes")
    assert not core.figure_supported("40", " trillion", "a 40t load")
    assert core.extract_figures("worth $4T") == [("4", "T")]


# --------------------------------------------------------------------------- #
# State
# --------------------------------------------------------------------------- #
def test_episode_number_is_stable(tmp_path):
    ledger = {"2026-11-24": 1}
    assert core.episode_number("2026-11-24", ledger) == 1
    assert core.episode_number("2026-11-25", ledger) == 2
    core.save_ledger(tmp_path, {"2026-11-24": 1, "2026-11-25": 2})
    assert core.load_ledger(tmp_path) == {"2026-11-24": 1, "2026-11-25": 2}


NOW = datetime(2026, 11, 27, 7, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "edition, last_hours_ago, override, hours, anchored, half_life, capped",
    [
        # Anchored on the last episode: age does not count (no half-life).
        ({}, 24, None, 36, True, None, False),  # daily: same 36 h as before
        ({}, 72, None, 84, True, None, False),  # every three days
        ({}, 19 * 24, None, 168, True, None, True),  # long gap: capped at a week
        ({"max_window_hours": 240}, 19 * 24, None, 240, True, None, True),
        ({"half_life_hours": 10}, 72, None, 84, True, None, False),  # ignored when anchored
        # Not anchored: counted back from now, newer stories favoured.
        ({}, None, None, 36, False, 18, False),  # first episode
        ({"window": "fixed"}, 72, None, 36, False, 18, False),  # the old behaviour
        ({"half_life_hours": 10}, None, None, 36, False, 10, False),  # explicit wins
        ({}, 72, 12, 12, False, 6, False),  # --hours
    ],
)
def test_collection_window(edition, last_hours_ago, override, hours, anchored, half_life, capped):
    show = make_show(edition=edition)
    last = None if last_hours_ago is None else NOW - timedelta(hours=last_hours_ago)
    window = core.collection_window(show["edition"], NOW, last, override)
    assert (window["hours"], window["anchored"], window["half_life_hours"], window["capped"]) == (
        hours, anchored, half_life, capped,
    )


def test_age_only_counts_when_the_window_is_not_anchored():
    old = {"title": "x", "url": "u", "ts": core.iso(NOW - timedelta(hours=80)), "source_weight": 1.0, "topic": "news"}
    show = make_show()
    show["edition"].update(decay=False, half_life_hours=None)
    assert core.score_item(dict(old), show, NOW)["score"] == pytest.approx(1.0)
    show["edition"].update(decay=True, half_life_hours=40)
    assert core.score_item(dict(old), show, NOW)["score"] == pytest.approx(0.25)


def test_last_collection_uses_rendered_episodes_only(home):
    data = home / "data"
    # An episode from the old ledger format: its time comes from selected.json.
    (data / "2026-11-24").mkdir()
    (data / "2026-11-24" / "selected.json").write_text(
        json.dumps({"generated_at": "2026-11-24T07:00:00+00:00", "selected": []}), encoding="utf-8"
    )
    (home / "state" / "editions.json").write_text(json.dumps({"2026-11-24": 1}), encoding="utf-8")
    # data/2026-11-25 was collected but never rendered: it must not move the anchor.
    assert core.last_collection(home) == ("2026-11-24", 1, datetime(2026, 11, 24, 7, tzinfo=timezone.utc))
    core.record_episode(home, "2026-11-25", 2, "2026-11-25T07:00:00+00:00")
    assert core.last_collection(home)[0] == "2026-11-25"
    assert core.last_collection(home, exclude="2026-11-25")[0] == "2026-11-24"
    assert core.load_ledger(home) == {"2026-11-24": 1, "2026-11-25": 2}


# What a hand edit or an editor can leave behind. None of it may count as "no episodes yet".
BROKEN_EDITIONS = {
    "trailing comma": b'{\n  "2026-12-22": {"number": 41},\n}',
    "empty file": b"",
    "not UTF-8": '{"2026-12-22": {"number": 41}}'.encode("utf-16"),
    "a list": b"[]",
    "no number": b'{"2026-12-22": {"collected_at": null}}',
    "empty entry": b'{"2026-12-22": null}',
    "not a number": b'{"2026-12-22": {"number": "forty-one"}}',
    "a boolean": b'{"2026-12-22": {"number": true}}',
    "infinity": b'{"2026-12-22": {"number": Infinity}}',
}
broken_editions = pytest.mark.parametrize("content", BROKEN_EDITIONS.values(), ids=BROKEN_EDITIONS.keys())


@broken_editions
def test_a_broken_ledger_is_an_error_and_is_not_overwritten(home, content):
    path = home / "state" / "editions.json"
    path.write_bytes(content)
    with pytest.raises(core.ConfigError, match="editions.json"):
        core.load_ledger(home)
    with pytest.raises(core.ConfigError, match="editions.json"):
        core.record_episode(home, "2026-12-24", 1, None)
    assert path.read_bytes() == content


def test_a_ledger_with_a_byte_order_mark_is_read(home):
    path = home / "state" / "editions.json"
    path.write_bytes(b"\xef\xbb\xbf" + b'{"2026-12-21": 40, "2026-12-22": {"number": 41}}')
    assert core.load_ledger(home) == {"2026-12-21": 40, "2026-12-22": 41}
    core.record_episode(home, "2026-12-24", 42, None)
    assert core.load_ledger(home) == {"2026-12-21": 40, "2026-12-22": 41, "2026-12-24": 42}


@pytest.mark.parametrize("command", ["collect", "render", "state"])
def test_commands_stop_at_a_broken_ledger(home, capsys, monkeypatch, command):
    path = home / "state" / "editions.json"
    path.write_bytes(BROKEN_EDITIONS["trailing comma"])
    script_path = home / "data" / "2026-11-25" / "script.md"
    script_path.write_text(script("## 01 · Hello\nANA: Hi.\nBO: Hi.\n[Sources: 1]\n"), encoding="utf-8")
    monkeypatch.setattr(agentpodcast, "fetch", lambda url: pytest.fail("collect went on to the feeds"))
    args = {"collect": ["--date", "2026-12-24"], "render": [str(script_path)], "state": []}[command]
    assert agentpodcast.main([command, *args, "--home", str(home)]) == 2
    assert str(path) in capsys.readouterr().err
    assert path.read_bytes() == BROKEN_EDITIONS["trailing comma"]
    assert not (home / "data" / "2026-12-24").exists()
    assert not list((home / "output").glob("*.mp3"))


def test_doctor_reports_a_broken_ledger_and_goes_on(home, capsys):
    path = home / "state" / "editions.json"
    path.write_bytes(BROKEN_EDITIONS["trailing comma"])
    assert agentpodcast.main(["doctor", "--home", str(home), "--no-probe"]) == 1
    out = capsys.readouterr().out
    assert str(path) in out
    assert "MB free" in out
    assert "problem(s) found" in out


def test_doctor_reports_a_command_provider_that_is_not_installed(home, capsys):
    path = home / "config" / "show.yaml"
    path.write_text(path.read_text().replace('["ffmpeg"', '["no-such-tts-binary"'), encoding="utf-8")
    assert agentpodcast.main(["doctor", "--home", str(home), "--no-probe"]) == 1
    out = capsys.readouterr().out
    assert "no-such-tts-binary" in out
    assert "1 problem(s) found" in out


def test_doctor_probes_projects_like_feeds(home, capsys, monkeypatch):
    (home / "config" / "sources.yaml").write_text(
        "sources:\n"
        "  - {id: example, url: https://example.com/feed.xml, topic: news}\n"
        "projects:\n"
        "  - {id: typo, repo: owner/no-such-repo, topic: news}\n"
        "  - {id: paused, repo: owner/paused, topic: news, enabled: false}\n",
        encoding="utf-8",
    )
    down = {"https://github.com/owner/no-such-repo/releases.atom"}
    monkeypatch.setattr(
        agentpodcast, "probe_feed", lambda url: (False, "HTTP Error 404") if url in down else (True, "3 entries")
    )
    # One dead source is a warning; all of them is a problem, as in collect.
    assert agentpodcast.main(["doctor", "--home", str(home)]) == 0
    out = capsys.readouterr().out
    assert "typo · HTTP Error 404" in out and "example · 3 entries" in out
    assert "paused" not in out

    down.add("https://example.com/feed.xml")
    assert agentpodcast.main(["doctor", "--home", str(home)]) == 1
    assert "no source responded" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# Memory of covered stories
# --------------------------------------------------------------------------- #
APPLE = ("Apple unveils M5 chip", "Apple says the M5 chip brings faster graphics to the new MacBook Pro.")
APPLE_AGAIN = (
    "Apple's M5 chip arrives with faster GPU",
    "The new M5 processor powers the MacBook Pro and iPad Pro with a faster GPU.",
)


def covered_story(title, summary="", url=None, family=None):
    url = url or f"https://old.example/{abs(hash(title))}"
    return {"title": title, "url": url, "topic": "news", "family": family,
            "articles": [{"url": url, "title": title, "summary": summary}]}


def episode(number, stories, days_ago=1.0):
    when = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return {"edition": f"ed-{number}", "number": number, "when": when, "stories": stories}


def cluster_of(title, summary="", source="s1", score=1.0):
    story = {**item(title, source=source, summary=summary), "score": score}
    return {**story, "sources": [story["source_name"]], "items": [story]}


def same_story(left, right):
    return core._same_story([core._article_tokens(*left)], [core._article_tokens(*right)])


def test_salient_tokens_are_names_and_figures():
    assert core.salient_tokens("Shares of Nvidia rose 4.5% in 2026, Jensen Huang's company said.") == {
        "nvidia", "#4.5%", "jensen", "huang"
    }
    # A Title Case headline only gives its figures.
    assert core.salient_tokens("Apple Unveils The New M5 Chip Today") == {"m5"}
    # Figures are compared by value; days, generic institutions and two-letter capitals
    # name nothing in particular.
    assert core.salient_tokens("Revenue hit $57bn. It said on Tuesday the US and the AI unit grew.") == {"#5.7e+10"}
    assert "#5.7e+10" in core.salient_tokens("Revenue was 57 billion dollars.")
    assert core.salient_tokens("El Consejo de Ministros lo aprobó el martes.") == set()
    # A subject that opens two sentences counts; a one-off opener does not.
    assert core.salient_tokens("Nvidia beats forecasts. Nvidia said demand grew.") == {"nvidia"}
    assert core.salient_tokens("Shares fell. Analysts were surprised.") == set()


def test_a_rewritten_headline_is_the_same_story():
    assert same_story(APPLE, APPLE_AGAIN)
    assert same_story(
        ("Nvidia reports record $57bn revenue",
         "Nvidia posted quarterly revenue of $57bn, driven by demand from Microsoft and Meta."),
        ("Nvidia beats expectations as data centers boom",
         "Nvidia's revenue hit $57 billion in the quarter, with Microsoft and Meta among the buyers."),
    )


def test_stories_on_the_same_topic_are_not_the_same_story():
    # Their summaries share most words, but not their names and figures.
    assert not same_story(
        ("OpenAI releases GPT-6 with longer context",
         "OpenAI's new model GPT-6 supports a longer context window and is available in ChatGPT today."),
        ("Google launches Gemini 4 with longer context window",
         "Google's new Gemini 4 model supports a longer context window and is available in the Gemini app today."),
    )
    assert not same_story(APPLE, ("Apple releases iOS 26.2", "The update brings live translation to AirPods."))
    # Days and country codes are not names.
    assert not same_story(
        ("Meta cuts 600 jobs in its AI unit", "Meta said on Tuesday it would cut 600 jobs in the US."),
        ("Amazon launches an AI shopping agent", "Amazon said on Tuesday the agent is live in the US."),
    )
    # Every cabinet decision mentions the cabinet.
    assert not same_story(
        ("El Gobierno aprueba el decreto de vivienda",
         "El Consejo de Ministros ha aprobado este martes el decreto de vivienda."),
        ("El Gobierno aprueba la reforma fiscal", "El Consejo de Ministros ha aprobado este martes la reforma fiscal."),
    )
    # Short headlines are not compared by character pairs.
    assert not same_story(("Hermes: v1.2.3", ""), ("Hermes: v1.2.4", ""))


def test_a_new_release_of_a_covered_project_is_not_cooled_down():
    history = [episode(1, [covered_story("Hermes: v1.2.3", "Bug fixes for Hermes and the Gateway.")])]
    release = cluster_of("Hermes: v1.2.4", "Bug fixes for Hermes and the Gateway.")
    release["items"][0]["kind"] = "github"
    core.apply_memory([release], history, make_show())
    assert "cooldown" not in release and "covered_in" not in release


def test_an_article_already_cited_is_dropped():
    history = [episode(1, [covered_story("Old story", url="https://e.com/a?utm_source=x")])]
    kept, dropped = core.drop_covered([{**item("Old story"), "url": "https://e.com/a"}, item("New")], history)
    assert [entry["title"] for entry in kept] == ["New"]
    assert dropped[0]["covered_in"] == [{"edition": "ed-1", "number": 1}]


def test_a_covered_story_under_a_new_headline_is_cooled_down_and_marked():
    show = make_show()
    history = [episode(1, [covered_story(*APPLE)])]
    clusters = core.apply_memory(
        [cluster_of(*APPLE_AGAIN, score=1.0), cluster_of("Fresh story", source="s2", score=0.8)], history, show
    )
    assert [cluster["title"] for cluster in clusters] == ["Fresh story", APPLE_AGAIN[0]]
    again = clusters[1]
    assert again["score"] == 0.5
    assert again["covered_in"] == [{"edition": "ed-1", "number": 1}]
    assert again["cooldown"]["reasons"] == ["story in #1"]
    brief = core.render_brief(show, "ed-2", [again])
    assert "(covered in #1)" in brief
    assert "Already covered in episode #1 (ed-1)" in brief


def test_a_family_in_each_of_the_last_episodes_scores_lower():
    show = make_show(scoring={"families": [{"name": "apple", "words": ["Apple"], "max": 1}]})
    history = [
        episode(number, [covered_story(f"Apple story {number}", family="apple")], days_ago=4 - number)
        for number in (3, 2, 1)
    ]
    # A fourth, older episode is outside the cool-down.
    history.append(episode(0, [covered_story("Apple story 0", family="apple")], days_ago=5))
    family = cluster_of("Apple opens a store in Lagos", source="s1")
    fresh = cluster_of("Ferry service resumes in Lagos", source="s2")
    clusters = core.apply_memory([family, fresh], history, show)
    assert family["cooldown"]["factor"] == 0.125
    assert family["cooldown"]["reasons"] == ["family apple in #3", "family apple in #2", "family apple in #1"]
    assert "covered_in" not in family
    assert clusters[0] is fresh and "cooldown" not in fresh


def test_coverage_is_recorded_replaced_and_pruned(home):
    now = datetime.now(timezone.utc)
    story = {"title": "A story", "url": "https://e.com/a", "topic": "news", "family": None,
             "items": [{"title": "A story", "url": "https://e.com/a", "summary": "S."}]}
    core.record_coverage(home, "old", 1, core.iso(now - timedelta(days=9)), {1: story}, 30)
    core.record_coverage(home, "new", 2, core.iso(now - timedelta(days=1)), {1: story}, 7)
    core.record_coverage(home, "new", 2, core.iso(now - timedelta(days=1)), {3: story}, 7)
    coverage = core.load_coverage(home)
    assert list(coverage) == ["new"]  # `old` is past memory_days
    assert [entry["id"] for entry in coverage["new"]["stories"]] == [3]
    assert coverage["new"]["stories"][0]["articles"][0]["url"] == "https://e.com/a"
    history = core.recent_coverage(home, now, 7)
    assert [entry["edition"] for entry in history] == ["new"]
    assert core.recent_coverage(home, now, 7, exclude="new") == []
    assert core.recent_coverage(home, now, 0) == []


def test_the_last_episode_is_remembered_whatever_its_age(home):
    now = datetime.now(timezone.utc)
    story = {"title": "A story", "url": "https://e.com/a", "items": []}
    core.record_coverage(home, "first", 1, core.iso(now - timedelta(days=30)), {1: story}, 60)
    core.record_coverage(home, "weekly", 2, core.iso(now - timedelta(days=7, minutes=10)), {1: story}, 7)
    # A weekly show collecting a few minutes late still remembers its last episode.
    assert [entry["edition"] for entry in core.recent_coverage(home, now, 7)] == ["weekly"]
    assert list(core.load_coverage(home)) == ["weekly"]


def test_a_damaged_coverage_file_does_not_stop_collect(home):
    now = datetime.now(timezone.utc)
    stamp = core.iso(now - timedelta(days=1))
    (home / "state" / "covered.json").write_text(json.dumps({"editions": {
        "bad-number": {"number": "x", "collected_at": stamp, "stories": []},
        "bad-time": {"number": 1, "collected_at": "yesterday"},
        "bad-parts": {"number": 2, "collected_at": stamp, "stories": [
            "text", {"title": "Kept", "url": "https://e.com/k", "family": ["x"], "articles": "abc"},
            {"title": "Also", "articles": ["https://e.com/z", {"url": "https://e.com/a", "title": 5}]},
        ]},
        "not-a-record": [],
    }}), encoding="utf-8")
    history = core.recent_coverage(home, now, 7)
    assert [entry["edition"] for entry in history] == ["bad-parts"]
    kept, also = history[0]["stories"]
    assert kept["family"] is None
    assert kept["articles"] == [{"url": "https://e.com/k", "title": "Kept", "summary": ""}]
    assert also["articles"][0]["url"] == "https://e.com/a" and also["articles"][0]["title"] == ""
    assert core.drop_covered([{**item("K"), "url": "https://e.com/k"}], history)[1]
    core.apply_memory([cluster_of("Something else")], history, make_show())
    core.record_coverage(home, "next", 3, core.iso(now), {}, 7)
    assert sorted(core.load_coverage(home)) == ["bad-parts", "next"]


def test_memory_days_zero_leaves_the_file_alone(home):
    path = home / "state" / "covered.json"
    core.record_coverage(home, "one", 1, core.iso(datetime.now(timezone.utc)), {}, 7)
    before = path.read_text(encoding="utf-8")
    core.record_coverage(home, "two", 2, core.iso(datetime.now(timezone.utc)), {}, 0)
    assert path.read_text(encoding="utf-8") == before


def test_memory_settings_are_validated():
    assert make_show()["edition"]["memory_days"] == 7
    assert make_show()["edition"]["repeat_penalty"] == 0.5
    for bad in (-1, 400, float("inf"), float("nan")):
        with pytest.raises(core.ConfigError, match="memory_days"):
            make_show(edition={"memory_days": bad})
    for bad in (0, 1.5):
        with pytest.raises(core.ConfigError, match="repeat_penalty"):
            make_show(edition={"repeat_penalty": bad})


def test_collect_in_source_order_despite_opposite_download_orders(home, monkeypatch):
    (home / "config" / "sources.yaml").write_text(
        "sources:\n"
        "  - {id: front, name: Front, url: 'https://example.com/front', topic: news}\n"
        "  - {id: section, name: Section, url: 'https://example.com/section', topic: news}\n",
        encoding="utf-8",
    )
    clock = Mock()
    clock.now.return_value = NOW
    monkeypatch.setattr(agentpodcast, "datetime", clock)
    monkeypatch.setattr("helpers.datetime", clock)
    shared = ("Library opens", "https://example.com/library", 1, "")
    feeds = {
        "https://example.com/front": rss([shared]),
        "https://example.com/section": rss([("Train service resumes", "https://example.com/train", 1, ""), shared]),
    }

    # Hold one download until the other feed has finished parsing.
    submit = ThreadPoolExecutor.submit

    def submit_feed(pool, *args, **kwargs):
        future = submit(pool, *args, **kwargs)
        future.add_done_callback(lambda _: finished.set())
        return future

    def fetch(url):
        if url == slow:
            assert finished.wait(timeout=5)
        return feeds[url]

    monkeypatch.setattr(ThreadPoolExecutor, "submit", submit_feed)
    monkeypatch.setattr(agentpodcast, "fetch", fetch)
    results = []
    for slow in feeds:
        finished = Event()
        assert agentpodcast.main(["collect", "--home", str(home), "--date", "2026-11-26"]) == 0
        results.append((home / "data" / "2026-11-26" / "selected.json").read_bytes())
    assert results[0] == results[1]
    assert [(s["title"], s["source_id"]) for s in json.loads(results[0])["selected"]] == [
        ("Library opens", "front"), ("Train service resumes", "section"),
    ]


def test_collect_clusters_headlines_with_or_without_accents(home, monkeypatch):
    (home / "config" / "sources.yaml").write_text(
        "sources:\n"
        "  - id: a\n    name: A\n    url: https://example.com/a.xml\n    topic: news\n    weight: 2\n"
        "  - id: b\n    name: B\n    url: https://example.com/b.xml\n    topic: news\n"
        "projects: []\n",
        encoding="utf-8",
    )
    feeds = {
        "https://example.com/a.xml": rss([
            ("New Pokémon game delayed", "https://example.com/a-story", 1, "Synthetic A")
        ]),
        "https://example.com/b.xml": rss([
            ("New Pokemon game delayed", "https://example.com/b-story", 1, "Synthetic B")
        ]),
    }
    monkeypatch.setattr(agentpodcast, "fetch", lambda url: feeds[url])
    assert agentpodcast.main(["collect", "--home", str(home), "--date", "2026-11-26"]) == 0
    selected = json.loads(
        (home / "data" / "2026-11-26" / "selected.json").read_text(encoding="utf-8")
    )["selected"]
    assert len(selected) == 1
    assert selected[0]["title"] == "New Pokémon game delayed"
    assert selected[0]["sources"] == ["A", "B"]
    assert selected[0]["corroboration"] > 1.0


def test_collect_does_not_reselect_a_story_cited_in_the_last_episode(home, capsys, monkeypatch):
    yesterday = datetime.now(timezone.utc) - timedelta(hours=24)
    core.record_episode(home, "2026-11-25", 1, core.iso(yesterday))
    cited = {"title": "Covered story", "url": "https://e.com/covered", "topic": "news",
             "items": [{"title": "Covered story", "url": "https://e.com/covered", "summary": "x"}]}
    core.record_coverage(home, "2026-11-25", 1, core.iso(yesterday), {1: cited}, 7)
    feed = rss([("Covered story", "https://e.com/covered", 30, "x"), ("New story", "https://e.com/new", 2, "y")])
    monkeypatch.setattr(agentpodcast, "fetch", lambda url: feed)
    args = ["collect", "--home", str(home), "--date", "2026-11-26", "--show-all"]
    assert agentpodcast.main(args) == 0
    payload = json.loads((home / "data" / "2026-11-26" / "candidates.json").read_text(encoding="utf-8"))
    assert [story["title"] for story in payload["selected"]] == ["New story"]
    assert payload["covered"][0]["covered_in"][0]["number"] == 1
    assert payload["stats"]["items"] == 2
    out = capsys.readouterr().out
    assert "Already covered (1)" in out
    assert "#1 Covered story" in out


def test_collect_cluster_keeps_two_items_from_the_same_feed_apart(home, monkeypatch):
    (home / "config" / "sources.yaml").write_text(
        "sources:\n"
        "  - {id: a, name: A, url: 'https://example.com/a.xml', topic: news, weight: 3}\n"
        "  - {id: b, name: B, url: 'https://example.com/b.xml', topic: news}\n",
        encoding="utf-8",
    )
    feeds = {
        "https://example.com/a.xml": rss([
            ("Apple launches new cheap laptop computer today", "https://example.com/1", 1, ""),
        ]),
        "https://example.com/b.xml": rss([
            ("Apple launches new cheap laptop computer", "https://example.com/2", 2, ""),
            ("Apple launches new cheap laptop today", "https://example.com/3", 3, ""),
        ]),
    }
    monkeypatch.setattr(agentpodcast, "fetch", lambda url: feeds[url])
    args = ["collect", "--home", str(home), "--date", "2026-11-26", "--no-fetch-articles"]
    assert agentpodcast.main(args) == 0
    payload = json.loads((home / "data" / "2026-11-26" / "candidates.json").read_text(encoding="utf-8"))
    assert payload["stats"]["items"] == 3
    assert [[entry["source_id"] for entry in cluster["items"]] for cluster in payload["clusters"]] == [
        ["a", "b"], ["b"],
    ]
    assert len(payload["selected"]) == 2
    assert payload["clusters"][0]["corroboration"] > 1.0
    assert payload["clusters"][1]["corroboration"] == 1.0


def test_collecting_a_rendered_edition_again_ignores_its_own_memory(home, monkeypatch):
    stamp = core.iso(datetime.now(timezone.utc) - timedelta(hours=1))
    cited = {"title": "Own story", "url": "https://e.com/own", "items": []}
    core.record_episode(home, "2026-11-25", 1, stamp)
    core.record_coverage(home, "2026-11-25", 1, stamp, {1: cited}, 7)
    monkeypatch.setattr(agentpodcast, "fetch", lambda url: rss([("Own story", "https://e.com/own", 2, "x")]))
    args = ["collect", "--home", str(home), "--date", "2026-11-25", "--force", "--quiet"]
    assert agentpodcast.main(args) == 0
    payload = json.loads((home / "data" / "2026-11-25" / "selected.json").read_text(encoding="utf-8"))
    assert [story["title"] for story in payload["selected"]] == ["Own story"]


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


def test_init_refuses_to_run_from_the_show_copy(tmp_path, monkeypatch):
    target = tmp_path / "show"
    agentpodcast.command_init(argparse.Namespace(home=str(target), force=False))
    monkeypatch.setattr(agentpodcast, "__file__", str(target / "scripts" / "agentpodcast.py"))
    with pytest.raises(core.ConfigError, match="skill directory"):
        agentpodcast.command_init(argparse.Namespace(home=str(target), force=False, update=True))


def test_check_matches_unicode_hosts_and_reports_unknown_labels(home, capsys):
    config = home / "config" / "show.yaml"
    data = config.read_text(encoding="utf-8").replace("name: Ana", "name: Iñaki").replace("name: Bo", "name: 小林")
    config.write_text(data, encoding="utf-8")
    path = home / "draft.md"
    body = "## 01 · Hi\nIÑAKI: One.\n小林: Two.\n[Sources: 1]\n"
    path.write_text(script(body), encoding="utf-8")
    assert agentpodcast.main(["check", str(path), "--home", str(home)]) == 0
    capsys.readouterr()

    path.write_text(script(body + "李: Three.\n"), encoding="utf-8")
    assert agentpodcast.main(["check", str(path), "--home", str(home)]) == 1
    assert "unknown speaker label(s): 李" in capsys.readouterr().out


def test_check_uses_the_edition_of_the_script(home, capsys):
    older = home / "data" / "2026-11-24"
    older.mkdir()
    (older / "selected.json").write_text(
        json.dumps({"selected": [{"title": "a", "summary": "", "url": "u"}, {"title": "b", "summary": "", "url": "v"}]}),
        encoding="utf-8",
    )
    path = older / "script.md"
    path.write_text(
        script("## 01 · Hi\nANA: One.\nBO: Two.\n[Sources: 2]\n", edition="2026-11-24"), encoding="utf-8"
    )
    code = agentpodcast.main(["check", str(path), "--home", str(home)])
    assert code == 0, capsys.readouterr().out


def test_files_saved_with_a_bom_are_read(home, capsys):
    # Windows Notepad and other editors may start UTF-8 files with a byte order mark.
    config = home / "config" / "show.yaml"
    config.write_text(config.read_text(encoding="utf-8"), encoding="utf-8-sig")
    path = home / "draft.md"
    path.write_text(
        script("## 01 · Hi\nANA: One.\nBO: Two.\n[Sources: 1]\n", subtitle="With a BOM"),
        encoding="utf-8-sig",
    )
    assert agentpodcast.main(["check", str(path), "--home", str(home)]) == 0
    assert "Subtitle: With a BOM" in capsys.readouterr().out


def test_collect_covers_the_time_since_the_last_episode(home, capsys, monkeypatch):
    # The last episode was collected three days ago; a story from 60 h ago is in range.
    last = datetime.now(timezone.utc) - timedelta(hours=72)
    core.record_episode(home, "2026-11-20", 1, core.iso(last))
    feed = rss([("Story from day one", "https://e.com/old", 60, "x")])  # outside the old 36 h window
    monkeypatch.setattr(agentpodcast, "fetch", lambda url: feed)
    assert agentpodcast.main(["collect", "--home", str(home), "--date", "2026-11-23"]) == 0
    payload = json.loads((home / "data" / "2026-11-23" / "selected.json").read_text(encoding="utf-8"))
    assert payload["window"]["since"]["number"] == 1
    assert payload["window"]["hours"] == pytest.approx(84, abs=0.1)
    assert "Story from day one" in [story["title"] for story in payload["selected"]]
    assert "since episode #1" in capsys.readouterr().out
    brief = agentpodcast.main(["brief", "--home", str(home), "--edition", "2026-11-23"])
    assert brief == 0
    assert "since episode #1" in (home / "data" / "2026-11-23" / "brief.md").read_text(encoding="utf-8")


def three_sources(home, monkeypatch, down=()):
    """Two feeds and a project; the ones whose URL contains a word in `down` answer with an error."""
    (home / "config" / "sources.yaml").write_text(
        "sources:\n"
        "  - {id: one, name: One, url: https://one.example/feed, topic: news}\n"
        "  - {id: two, name: Two, url: https://two.example/feed, topic: news}\n"
        "projects:\n"
        "  - {id: tool, name: Tool, repo: owner/tool, topic: news}\n",
        encoding="utf-8",
    )

    def fetch(url):
        if any(word in url for word in down):
            raise RuntimeError("HTTPError: HTTP Error 500")
        return rss([(f"Story from {url}", f"{url}/story", 2, "x")])

    monkeypatch.setattr(agentpodcast, "fetch", fetch)


ALL_DOWN = ("one.example", "two.example", "owner/tool")


@pytest.mark.parametrize("flags", [[], ["--quiet"]], ids=["loud", "quiet"])
def test_collect_keeps_the_selection_when_every_source_is_down(home, capsys, monkeypatch, flags):
    args = ["collect", "--home", str(home), "--date", "2026-11-26", *flags]
    three_sources(home, monkeypatch)
    assert agentpodcast.main(args) == 0
    edition = home / "data" / "2026-11-26"
    (edition / "articles").mkdir()
    (edition / "articles" / "1.txt").write_text("The article.\n", encoding="utf-8")
    before = {path: path.read_bytes() for path in edition.rglob("*") if path.is_file()}
    assert len(json.loads((edition / "selected.json").read_text(encoding="utf-8"))["selected"]) == 2
    capsys.readouterr()

    three_sources(home, monkeypatch, down=ALL_DOWN)
    assert agentpodcast.main(args) == 2
    assert {path: path.read_bytes() for path in edition.rglob("*") if path.is_file()} == before
    output = capsys.readouterr()
    assert output.out == ""
    assert "no source responded (one, two, tool)" in output.err
    assert output.err.count("HTTP Error 500") == 3


def test_collect_leaves_no_empty_edition_when_every_source_is_down(home, monkeypatch):
    three_sources(home, monkeypatch, down=ALL_DOWN)
    assert agentpodcast.main(["collect", "--home", str(home), "--date", "2026-11-26"]) == 2
    assert not (home / "data" / "2026-11-26").exists()


def test_quiet_collect_goes_on_without_a_dead_source_and_reports_it(home, capsys, monkeypatch):
    three_sources(home, monkeypatch, down=("one.example", "owner/tool"))
    assert agentpodcast.main(["collect", "--home", str(home), "--date", "2026-11-26", "--quiet"]) == 0
    selected = home / "data" / "2026-11-26" / "selected.json"
    assert len(json.loads(selected.read_text(encoding="utf-8"))["selected"]) == 1
    output = capsys.readouterr()
    assert output.out == f"{selected}\n"
    assert "One: HTTPError" in output.err
    assert "Tool: HTTPError" in output.err
    assert "Two" not in output.err


def test_collect_does_not_replace_the_selection_under_a_script(home, capsys, monkeypatch):
    edition = home / "data" / "2026-11-25"
    (edition / "script.md").write_text(script("## 01 · Hi\nANA: a\nBO: b\n[Sources: 1]\n"), encoding="utf-8")
    before = (edition / "selected.json").read_text(encoding="utf-8")
    args = ["collect", "--home", str(home), "--date", "2026-11-25", "--quiet"]
    assert agentpodcast.main(args) == 2
    assert "--force" in capsys.readouterr().err
    assert (edition / "selected.json").read_text(encoding="utf-8") == before

    monkeypatch.setattr(agentpodcast, "fetch", lambda url: rss([("New story", "https://e.com/n", 1, "x")]))
    assert agentpodcast.main(args + ["--force"]) == 0
    assert "New story" in (edition / "selected.json").read_text(encoding="utf-8")


def test_bad_frontmatter_is_a_clean_error(home, capsys):
    path = home / "bad.md"
    path.write_text("---\n: [bad\n---\n", encoding="utf-8")
    assert agentpodcast.main(["check", str(path), "--home", str(home)]) == 2
    assert "frontmatter" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["episode.wav", "episode.m4a", "episode"])
def test_render_rejects_non_mp3_output_before_synthesis(home, monkeypatch, capsys, name):
    script_path = home / "data" / "2026-11-25" / "script.md"
    script_path.write_text(
        script("## 01 · Hello\nANA: Welcome.\nBO: Thanks.\n[Sources: 1]\n"), encoding="utf-8"
    )
    synthesis = Mock(side_effect=AssertionError("synthesis must not start"))
    monkeypatch.setattr(audio, "synthesise", synthesis)
    monkeypatch.setattr(audio, "silence", Mock())
    target = home / name
    assert agentpodcast.main(["render", str(script_path), "--out", str(target), "--home", str(home)]) == 2
    assert ".mp3" in capsys.readouterr().err
    synthesis.assert_not_called()
    assert not target.exists()


@needs_ffmpeg()
@pytest.mark.parametrize("name", [None, "custom.MP3"])
def test_render_builds_an_mp3(tmp_path, name):
    # A quote in the path must survive the ffmpeg concat list.
    home = write_home(tmp_path / "O'Brien")
    show = core.load_show(home)
    script_path = home / "data" / "2026-11-25" / "script.md"
    script_path.write_text(
        script("## 01 · Hello\nANA: Welcome.\nBO: Thanks.\n[Sources: 1]\n"), encoding="utf-8"
    )
    target = home / name if name else None
    result = audio.render(home, show, script_path, target)
    if target is not None:
        assert Path(result["path"]) == target
    assert Path(result["path"]).exists()
    assert result["duration"] > 0
    assert core.load_ledger(home) == {"2026-11-25": 1}
    assert Path(result["sources"]).exists()
    covered = core.load_coverage(home)["2026-11-25"]
    assert covered["number"] == 1
    assert [story["url"] for story in covered["stories"]] == ["https://example.com/story"]


@needs_ffmpeg()
def test_render_remembers_only_the_cited_stories(home):
    edition = home / "data" / "2026-11-25"
    stories = [
        {"title": f"Story {n}", "summary": "S.", "url": f"https://e.com/{n}", "source_name": "Example",
         "topic": "news", "sources": ["Example"]}
        for n in (1, 2)
    ]
    (edition / "selected.json").write_text(json.dumps({"selected": stories}), encoding="utf-8")
    script_path = edition / "script.md"
    script_path.write_text(script("## 01 · Two\nANA: One.\nBO: Two.\n[Sources: 2]\n"), encoding="utf-8")
    audio.render(home, core.load_show(home), script_path)
    covered = core.load_coverage(home)["2026-11-25"]["stories"]
    assert [(story["id"], story["url"]) for story in covered] == [(2, "https://e.com/2")]
    assert covered[0]["articles"][0]["source_name"] == "Example"


@needs_ffmpeg()
def test_second_render_reuses_cached_lines(home):
    show = core.load_show(home)
    script_path = home / "data" / "2026-11-25" / "script.md"
    script_path.write_text(
        script("## 01 · Hello\nANA: Welcome.\nBO: Thanks.\n[Sources: 1]\n"), encoding="utf-8"
    )
    assert audio.render(home, show, script_path)["reused"] == 0
    assert audio.render(home, show, script_path)["reused"] == 2
    assert core.load_ledger(home) == {"2026-11-25": 1}


def dry_run(home, body, **audio_settings):
    show = core.load_show(home)
    show["audio"].update(audio_settings)
    path = home / "data" / "2026-11-25" / "script.md"
    path.write_text(script(body), encoding="utf-8")
    return show, path, audio.render(home, show, path, dry_run=True)


def test_dry_run_splits_cached_and_new_lines(home, monkeypatch, capsys):
    monkeypatch.setattr(audio, "synthesise", Mock(side_effect=AssertionError("the provider was called")))
    monkeypatch.setattr(audio, "run", Mock(side_effect=AssertionError("ffmpeg was called")))
    show = core.load_show(home)
    cache = home / "cache" / "tts"
    for edition in ("2026-11-24", "2026-11-25"):
        (cache / edition).mkdir(parents=True)
    ana, bo = show["hosts"]
    (cache / "2026-11-25" / f"{audio.segment_key('Welcome.', ana, show['audio'])}.wav").write_bytes(b"wav")
    # An empty file is not a finished line, and the same text in another voice is another line.
    (cache / "2026-11-25" / f"{audio.segment_key('Thanks.', bo, show['audio'])}.wav").write_bytes(b"")
    body = "## 01 · Hello\nANA: Welcome.\nBO: Welcome.\nANA: Goodbye.\nBO: Thanks.\nANA: Goodbye.\n[Sources: 1]\n"
    script_path = home / "data" / "2026-11-25" / "script.md"
    script_path.write_text(script(body), encoding="utf-8")
    before = {path: path.stat().st_mtime_ns for path in home.rglob("*")}

    assert agentpodcast.main(["render", str(script_path), "--dry-run", "--home", str(home)]) == 0

    out = capsys.readouterr().out
    assert "To synthesise: 3 lines, 23 characters" in out
    assert "Already cached: 2 lines, 16 characters" in out
    assert "cost" not in out
    assert {path: path.stat().st_mtime_ns for path in home.rglob("*")} == before


def test_dry_run_counts_the_text_after_replacements_and_its_cost(home, capsys):
    body = "## 01 · Hello\nANA: The *API*.\nBO: Yes.\n[Sources: 1]\n"
    _, _, result = dry_run(home, body, replacements={"API": "A P I"}, price_per_million_chars=15.0)
    assert result["new_chars"] == len("The A P I.") + len("Yes.")
    assert result["cost"] == pytest.approx(14 * 15 / 1_000_000)
    assert "Estimated cost: 0.0002 (at 15 per million characters)" in capsys.readouterr().out


@needs_ffmpeg()
def test_dry_run_agrees_with_the_render(home):
    body = "## 01 · Hello\nANA: Welcome.\nBO: Thanks.\nANA: Welcome.\n[Sources: 1]\n"
    show, path, before = dry_run(home, body)
    assert (before["new_lines"], before["cached_lines"]) == (2, 1)
    assert audio.render(home, show, path)["reused"] == before["cached_lines"]
    after = audio.render(home, show, path, dry_run=True)
    assert (after["new_lines"], after["cached_lines"]) == (0, 3)


def test_price_per_million_chars_is_validated():
    assert make_show()["audio"]["price_per_million_chars"] is None
    assert make_show(audio={"price_per_million_chars": "15"})["audio"]["price_per_million_chars"] == 15.0
    for wrong in (-1, "free", float("nan")):
        with pytest.raises(core.ConfigError, match="price_per_million_chars"):
            make_show(audio={"price_per_million_chars": wrong})


def test_command_provider_uses_stdin_without_text_placeholder(tmp_path):
    out = tmp_path / "out.wav"
    # Copies the raw bytes, so the test sees exactly what the engine sent: UTF-8 on every OS.
    copy_stdin = "import sys; open(sys.argv[1], 'wb').write(sys.stdin.buffer.read())"
    text = "hello {voice} · こんにちは · łódź"
    audio.synth_command(text, "v1", out, [sys.executable, "-c", copy_stdin, "{out}"])
    assert out.read_bytes() == text.encode("utf-8")


def test_skill_version_matches_the_engine():
    skill = (Path(__file__).resolve().parents[1] / "skills" / "agent-podcast" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert f"\nversion: {core.VERSION}\n" in skill


def test_check_writes_utf8_to_redirected_streams(home):
    draft = home / "utf8-draft.md"
    draft.write_text(
        script("## 中文标题\nANA: One.\nBO: Two.\n李: Three.\nOther: Four.\n[Sources: 1]\n"),
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}

    def check(path):
        return subprocess.run(
            [sys.executable, agentpodcast.__file__, "check", str(path), "--home", str(home)],
            env=env,
            capture_output=True,
            timeout=20,
        )

    result = check(draft)
    assert result.returncode == 1, result.stderr.decode("utf-8", errors="replace")
    assert "中文标题" in result.stdout.decode("utf-8")
    assert "unknown speaker label(s):" in result.stdout.decode("utf-8")
    assert not result.stderr

    missing = home / "不存在.md"
    result = check(missing)
    assert result.returncode == 2
    assert "script not found:" in result.stderr.decode("utf-8")
    assert missing.name in result.stderr.decode("utf-8")


def test_matches_respects_unicode_word_boundaries():
    assert not core.matches("Новый трактор", "рак")
    assert not core.matches("Był tam", "by")
    assert not core.matches("καλημέρα", "μέρα")
    assert core.matches("Рак!", "рак")
    assert core.matches("By tam", "by")
    assert core.matches("Μια μέρα.", "μέρα")
    assert core.matches("one_two_three", "two")


def test_matches_keeps_cjk_substring_search():
    assert core.matches("中国新闻", "新闻")
    assert core.matches("東京都", "東京")
    assert core.matches("한국어", "한국")


@pytest.mark.parametrize(
    ("text", "keyword"),
    [
        ("使用AI技术", "AI"),
        ("苹果发布iPhone新机", "iPhone"),
        ("AIが変える未来", "AI"),
        ("AI가 바꾼다", "AI"),
        ("อ่านข่าววันนี้", "ข่าว"),
        ("苹果发布iPhone新机", "新机"),
        ("5G手机销量", "手机"),
        ("AI芯片出口", "芯片"),
        ("NVIDIA株価", "株価"),
        ("KBS뉴스", "뉴스"),
    ],
)
def test_matches_keywords_next_to_unspaced_scripts(text, keyword):
    assert core.matches(text, keyword)


@pytest.mark.parametrize(
    "line",
    [
        "**HOST:** Text.",
        "**HOST**: Text.",
        "_HOST:_ Text.",
        "- HOST: Text.",
        "* **HOST:** Text.",
        "2. HOST: Text.",
        "HOST : Text.",
        "HOST\u00a0: Text.",
        "HOST：Text.",
        "HOST:Text.",
    ],
)
def test_a_known_label_is_read_however_it_is_written(line):
    show = make_show(hosts=[{"name": "Host", "voice": "v"}])
    text = script(f"## 01 · Hello\nHOST: First.\n{line}\n[Sources: 1]\n")
    report = core.validate_script(text, show, sources_map())
    assert report["blocks"][0]["lines"][1:] == [{"speaker": "Host", "text": "Text."}]
    assert not report["errors"]


@pytest.mark.parametrize(
    "line",
    [
        "and the rest of the sentence.",
        "NEWS ANCHOR: Text.",
        "GUEST:Text.",
        "HOST:",
        "**HOST:**",
        "> A quote.",
        "# A heading",
        "##02 · A block without the space",
    ],
)
def test_a_line_that_would_not_be_spoken_is_an_error(line):
    show = make_show(hosts=[{"name": "Host", "voice": "v"}])
    text = script(f"## 01 · Hello\nHOST: First.\n{line}\n[Sources: 1]\n")
    report = core.validate_script(text, show, sources_map())
    assert len(report["errors"]) == 1
    assert "not be spoken" in report["errors"][0] and f"`{line}`" in report["errors"][0]


def test_long_lines_that_would_not_be_spoken_are_quoted_by_their_start():
    show = make_show(hosts=[{"name": "Host", "voice": "v"}])
    text = script(f"## 01 · Hello\nHOST: First.\n{'word ' * 50}\n[Sources: 1]\n")
    (error,) = core.validate_script(text, show, sources_map())["errors"]
    assert "`word word" in error and len(error) < 200


def test_rules_and_text_outside_the_blocks_are_not_errors():
    show = make_show(hosts=[{"name": "Host", "voice": "v"}])
    text = script(
        "# My show\nA note.\n\n## 01 · Hello\nHOST: First.\n[Sources: 1]\n\n---\n\n"
        "### Appendix\nNot part of the episode.\n"
    )
    assert not core.validate_script(text, show, sources_map())["errors"]


def test_emphasis_and_underscores_keep_their_meaning():
    show = make_show(hosts=[{"name": "Ana_", "voice": "v"}])
    text = script("## 01 · Hello\nANA_: *Really?* Yes.\n**ANA_**: *Really?* Yes.\n[Sources: 1]\n")
    _, blocks = core.parse_script(text, show["hosts"])
    assert [line["text"] for line in blocks[0]["lines"]] == ["*Really?* Yes."] * 2
