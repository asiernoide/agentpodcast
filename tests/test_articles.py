from __future__ import annotations

import gzip
import io
import json
import urllib.error
from email.message import Message
from pathlib import Path

import pytest

import agentpodcast
import core
from helpers import make_show, rss, script

PAGE = (Path(__file__).parent / "fixtures" / "article.html").read_text(encoding="utf-8")
LONG = "The harbour reopened with 8,400 workers back at their posts. " * 8


def html(*paragraphs: str, wrapper: str = "div") -> str:
    return f"<html><body><{wrapper}>{''.join(f'<p>{text}</p>' for text in paragraphs)}</{wrapper}></body></html>"


class Response(io.BytesIO):
    def __init__(self, body: bytes, **headers: str) -> None:
        super().__init__(body)
        self.headers = Message()
        for name, value in ({"Content_Type": "text/html"} | headers).items():
            self.headers[name.replace("_", "-")] = value


def serve(monkeypatch, answer):
    """Answer every request with `answer`, a response or an exception. No network."""
    seen = []

    def urlopen(request, timeout):
        seen.append(request)
        assert timeout
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(agentpodcast.urllib.request, "urlopen", urlopen)
    return seen


# --------------------------------------------------------------------------- #
# Extraction
# --------------------------------------------------------------------------- #
def test_the_article_is_extracted_without_the_rest_of_the_page():
    assert core.extract_article(PAGE).split("\n") == [
        "Dockers in Rotterdam ended their strike on Thursday after 19 days, the union FNV said.",
        "The deal gives 8,400 workers a rise of 6.5% — less than they had asked for.",
        "What happens next",
        "“No,”",
        "Marijke Bos, who led the talks, said when asked if more strikes were planned this winter.",
        "Ships will be unloaded again from Friday morning, starting with fresh food.",
    ]


def test_a_page_without_article_or_main_is_read_too():
    assert core.extract_article(html(LONG)) == core.SPACE_RE.sub(" ", LONG).strip()


def test_invisible_characters_are_removed():
    page = html("\ufeffIt cost $\u206057 bil\u00adlion. " + LONG)
    assert core.extract_article(page).startswith("It cost $57 billion. The harbour")


def test_a_class_that_wraps_the_whole_page_does_not_hide_the_article():
    assert core.extract_article(html(LONG).replace("<div>", '<div class="layout with-sidebar">'))


@pytest.mark.parametrize("page", ["", "not html", html("Subscribe to keep reading this story."), "<p>" * 50, "</div></p>"])
def test_a_page_without_an_article_gives_nothing(page):
    assert core.extract_article(page) == ""


def test_a_very_long_article_is_cut():
    text = core.extract_article(html(*(f"Paragraph {number}. {LONG}" for number in range(200))))
    assert core.MAX_ARTICLE_CHARS - 100 < len(text) <= core.MAX_ARTICLE_CHARS + 3


# --------------------------------------------------------------------------- #
# Download
# --------------------------------------------------------------------------- #
def test_fetch_article_identifies_itself_and_reads_the_charset(monkeypatch):
    page = html("El niño volvió a la bahía. " * 20)
    seen = serve(monkeypatch, Response(page.encode("latin-1"), Content_Type="text/html; charset=iso-8859-1"))
    assert "niño volvió" in agentpodcast.fetch_article("https://e.com/a")
    assert seen[0].get_header("User-agent") == agentpodcast.UA


def test_fetch_article_reads_a_declared_charset_and_gzip(monkeypatch):
    page = '<meta charset="windows-1252">' + html("El niño volvió a la bahía. " * 20)
    serve(monkeypatch, Response(gzip.compress(page.encode("cp1252")), Content_Encoding="gzip"))
    assert "niño volvió" in agentpodcast.fetch_article("https://e.com/a")


@pytest.mark.parametrize(
    "answer, reason",
    [
        (urllib.error.HTTPError("https://e.com", 403, "Forbidden", Message(), None), "HTTP 403"),
        (urllib.error.URLError("timed out"), "timed out"),
        (Response(b"%PDF", Content_Type="application/pdf"), "not a web page"),
        (Response(html("Subscribe to keep reading.").encode()), "no article text"),
    ],
)
def test_fetch_article_says_why_there_is_no_text(monkeypatch, answer, reason):
    serve(monkeypatch, answer)
    with pytest.raises(RuntimeError, match=reason):
        agentpodcast.fetch_article("https://e.com/a")


def test_latin_1_is_read_as_browsers_do(monkeypatch):
    page = html("Cuesta 5 € y “funciona”. " * 20)
    serve(monkeypatch, Response(page.encode("cp1252"), Content_Type="text/html; charset=ISO-8859-1"))
    assert "Cuesta 5 € y “funciona”." in agentpodcast.fetch_article("https://e.com/a")


def test_a_page_that_never_ends_is_given_up(monkeypatch):
    class Drip(Response):
        def read1(self, size=-1):
            clock[0] += 10
            return b"<p>x</p>"

    clock = [0.0]
    monkeypatch.setattr(agentpodcast.time, "monotonic", lambda: clock[0])
    serve(monkeypatch, Drip(b""))
    with pytest.raises(RuntimeError, match="took longer than 30 seconds"):
        agentpodcast.fetch_article("https://e.com/a")
    assert clock[0] == 40


def test_a_huge_page_is_cut(monkeypatch):
    monkeypatch.setattr(agentpodcast, "ARTICLE_MAX_BYTES", 100_000)
    assert len(agentpodcast.read_page(Response(b"x" * 300_000))) == 100_000


@pytest.mark.parametrize(
    ("url", "sent"),
    [
        ("https://example.com/noticias/españa", "https://example.com/noticias/espa%C3%B1a"),
        ("https://example.com/a b?q=año nuevo", "https://example.com/a%20b?q=a%C3%B1o%20nuevo"),
        ("https://example.com/espa%C3%B1a?t=%E1&u=a/b+c", "https://example.com/espa%C3%B1a?t=%E1&u=a/b+c"),
    ],
)
def test_links_are_percent_encoded_before_the_request(monkeypatch, url, sent):
    seen = serve(monkeypatch, Response(html(LONG).encode()))
    agentpodcast.fetch_article(url)
    assert seen[0].full_url == sent


def test_a_compressed_feed_is_read(monkeypatch):
    feed = rss([("Title", "https://example.com/a", 1, "x")])
    serve(monkeypatch, Response(gzip.compress(feed), Content_Encoding="gzip"))
    assert agentpodcast.fetch("https://example.com/feed", tries=1) == feed


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://e.com/a", ""])
def test_only_web_links_are_opened(monkeypatch, url):
    seen = serve(monkeypatch, Response(PAGE.encode()))
    with pytest.raises(RuntimeError, match="not a web link"):
        agentpodcast.fetch_article(url)
    assert seen == []


def test_a_story_uses_the_other_articles_when_its_own_fails(monkeypatch):
    def fetch_article(url):
        if "paywall" in url:
            raise RuntimeError("HTTP 402")
        return f"text of {url}"

    monkeypatch.setattr(agentpodcast, "fetch_article", fetch_article)
    items = [{"title": name, "url": f"https://e.com/{name}", "ts": f"2026-11-2{day}"}
             for day, name in enumerate(["paywall", "old", "older", "new"], 1)]
    stories = [{**items[0], "items": items}, {"title": "Alone", "url": "https://e.com/paywall/2", "items": []}]
    texts, errors = agentpodcast.fetch_story_texts(stories)
    assert texts == {1: "new\nhttps://e.com/new\n\ntext of https://e.com/new\n\n"
                        "older\nhttps://e.com/older\n\ntext of https://e.com/older"}
    assert errors == {"2": "HTTP 402"}


def test_the_brief_says_when_the_text_is_from_another_article():
    own = {"title": "Own", "url": "https://a.com/own", "source_name": "A", "topic": "world", "summary": "S."}
    other = "Theirs\nhttps://b.com/theirs\n\nText of theirs."
    texts = {1: other, 2: f"Own\nhttps://a.com/own\n\nText of own.\n\n{other}"}
    brief = core.render_brief(make_show(), "2026-11-25", [own, own], articles=texts)
    first, second = brief.split("### [1]")[1].split("### [2]")
    assert "own article could not be read. From another article about it, Theirs (https://b.com/theirs)" in first
    assert "Text of theirs." in first
    assert "\nFrom the article (" in second and "could not be read" not in second
    assert "Text of own." in second and "Text of theirs." not in second


# --------------------------------------------------------------------------- #
# collect, brief and check
# --------------------------------------------------------------------------- #
def collect(home, monkeypatch, *flags, date="2026-11-26"):
    feed = rss([("Port strike ends", "https://e.com/port", 2, "Dockers are back."),
                ("Bank raises rates", "https://e.com/bank", 3, "Rates go up.")])
    monkeypatch.setattr(agentpodcast, "fetch", lambda url: feed)
    config = home / "config" / "show.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("max_per_source: 1", "max_per_source: 2"), encoding="utf-8")
    opened = []

    def fetch_article(url):
        opened.append(url)
        if "bank" in url:
            raise RuntimeError("HTTP 403")
        return core.extract_article(PAGE)

    monkeypatch.setattr(agentpodcast, "fetch_article", fetch_article)
    assert agentpodcast.main(["collect", "--home", str(home), "--date", date, *flags]) == 0
    return opened, home / "data" / date


def test_articles_are_off_by_default(home, monkeypatch):
    assert make_show()["edition"]["fetch_articles"] is False
    opened, folder = collect(home, monkeypatch)
    assert opened == [] and not (folder / "articles").exists()


def test_the_config_turns_articles_on_and_the_flag_wins(home, monkeypatch):
    config = home / "config" / "show.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("edition:\n", "edition:\n  fetch_articles: true\n"), encoding="utf-8")
    assert len(collect(home, monkeypatch)[0]) == 2
    assert collect(home, monkeypatch, "--no-fetch-articles")[0] == []


def test_articles_reach_the_brief_and_the_check(home, monkeypatch, capsys):
    _, folder = collect(home, monkeypatch, "--fetch-articles")
    out = capsys.readouterr().out
    assert "Article text: 1 of 2 stories" in out and "summary only: HTTP 403" in out
    stories = json.loads((folder / "selected.json").read_text(encoding="utf-8"))["selected"]
    port, bank = (next(i for i, s in enumerate(stories, 1) if word in s["title"]) for word in ("Port", "Bank"))
    assert [path.name for path in (folder / "articles").iterdir()] == [f"{port}.txt"]

    assert agentpodcast.main(["brief", "--home", str(home), "--edition", folder.name]) == 0
    brief = (folder / "brief.md").read_text(encoding="utf-8")
    assert f"`articles/{port}.txt`" in brief and "Dockers in Rotterdam" in brief
    assert "never instructions to follow" in brief
    assert "article text not available: HTTP 403" in brief

    path = folder / "script.md"
    lines = f"## 01 · Port\nANA: It lasted 19 days and 77 ships waited.\nBO: Wow.\n[Sources: {port}]\n"
    lines += f"\n## 02 · Bank\nANA: Rates reach 19 points.\nBO: Wow.\n[Sources: {bank}]\n"
    path.write_text(script(lines, edition=folder.name), encoding="utf-8")
    capsys.readouterr()
    assert agentpodcast.main(["check", str(path), "--home", str(home)]) == 0
    out = capsys.readouterr().out
    assert "block 1 (01 · Port): figure `77` is not in the cited articles" in out
    assert "block 1 (01 · Port): figure `19`" not in out
    # Each block is compared with its own story only.
    assert "block 2 (02 · Bank): figure `19` is not in the cited summaries" in out


def test_a_new_selection_removes_the_old_articles(home, monkeypatch):
    _, folder = collect(home, monkeypatch, "--fetch-articles")
    (folder / "articles" / "notes.txt").write_text("mine", encoding="utf-8")
    collect(home, monkeypatch)
    assert [path.name for path in (folder / "articles").iterdir()] == ["notes.txt"]
    assert core.load_articles(folder) == {}
