#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["feedparser>=6", "PyYAML>=6", "edge-tts>=6"]
# ///
"""Agent Podcast: feeds in, episode out.

Usage (from the skill directory, once):
    uv run scripts/agentpodcast.py init --home ~/Podcasts/my-show

Then, with the show's own copy (it finds its home by itself):
    uv run ~/Podcasts/my-show/scripts/agentpodcast.py doctor
    uv run ~/Podcasts/my-show/scripts/agentpodcast.py collect
    uv run ~/Podcasts/my-show/scripts/agentpodcast.py brief
    uv run ~/Podcasts/my-show/scripts/agentpodcast.py check <script.md>
    uv run ~/Podcasts/my-show/scripts/agentpodcast.py render <script.md>
"""

from __future__ import annotations

import argparse
import asyncio
import concurrent.futures
import json
import os
import shutil
import socket
import sys
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core import (
    CACHE_DIR,
    CONFIG_DIR,
    DATA_DIR,
    OUTPUT_DIR,
    RETIRED_KEYS,
    STATE_DIR,
    TEXT_ENCODING,
    VERSION,
    ConfigError,
    ScriptError,
    apply_memory,
    check_edition,
    cluster_items,
    collection_window,
    drop_covered,
    iso,
    last_collection,
    load_ledger,
    load_show,
    load_yaml,
    load_source_map,
    load_sources,
    parse_feed,
    parse_github_releases,
    render_brief,
    score_item,
    script_edition,
    quota_hint,
    recent_coverage,
    select_stories,
    split_frontmatter,
    unknown_keys,
    validate_script,
)

UA = f"AgentPodcast/{VERSION} (+https://github.com/asiernoide/agentpodcast)"
GITHUB_RELEASES = "https://github.com/{repo}/releases.atom"


# --------------------------------------------------------------------------- #
# Output helpers
# --------------------------------------------------------------------------- #
def say(message: str = "") -> None:
    print(message, flush=True)


def ok(message: str) -> None:
    print(f"  [ OK ] {message}")


def fail(message: str) -> None:
    print(f"  [FAIL] {message}")


def warn(message: str) -> None:
    print(f"  [WARN] {message}")


# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
def default_home() -> Path:
    return Path.home() / "Podcasts" / "my-show"


def resolve_home(value: str | None, *, allow_missing: bool = False) -> Path:
    if value:
        home = Path(value).expanduser().resolve()
    else:
        env = os.environ.get("AGENTPODCAST_HOME")
        if env:
            home = Path(env).expanduser().resolve()
        else:
            script_parent = Path(__file__).resolve().parent
            if (script_parent.parent / CONFIG_DIR / "show.yaml").exists():
                home = script_parent.parent
            elif (Path.cwd() / CONFIG_DIR / "show.yaml").exists():
                home = Path.cwd()
            else:
                home = default_home()
    if not allow_missing and not (home / CONFIG_DIR / "show.yaml").exists():
        raise ConfigError(
            f"no show at {home}. Run `init --home <dir>` first, or pass --home."
        )
    return home


def ensure_dirs(home: Path) -> None:
    for name in (CONFIG_DIR, DATA_DIR, OUTPUT_DIR, STATE_DIR, CACHE_DIR):
        (home / name).mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------- #
# init
# --------------------------------------------------------------------------- #
def command_init(args: argparse.Namespace) -> int:
    home = Path(args.home).expanduser().resolve() if args.home else default_home()
    source = Path(__file__).resolve().parent
    templates = source.parent / "templates"
    if source == (home / "scripts").resolve():
        raise ConfigError(
            "this is the show's own copy of the engine. Run `init` with the scripts "
            "in the skill directory (skills/agent-podcast/scripts/agentpodcast.py)."
        )
    if not (templates / "show.yaml").exists():
        raise ConfigError(
            f"templates not found at {templates}. Run `init` from the skill directory, "
            "not from a show."
        )
    ensure_dirs(home)
    update_only = bool(getattr(args, "update", False))
    force = bool(getattr(args, "force", False))
    written: list[str] = []
    if not update_only:
        for name in ("show.yaml", "sources.yaml"):
            target = home / CONFIG_DIR / name
            if target.exists() and not force:
                warn(f"{target} already exists; left untouched (use --force to overwrite)")
                continue
            shutil.copy2(templates / name, target)
            written.append(str(target))
    (home / "scripts").mkdir(parents=True, exist_ok=True)
    for script in source.glob("*.py"):
        target = home / "scripts" / script.name
        if target.exists() and not (force or update_only):
            continue
        shutil.copy2(script, target)
        written.append(str(target))
    say(f"Show directory: {home}")
    for path in written:
        say(f"  {'updated' if update_only else 'wrote'} {path}")
    if update_only:
        say("Engine refreshed. Configuration and data were left untouched.")
        return 0
    engine = home / "scripts" / "agentpodcast.py"
    say("")
    say("Next:")
    say(f"  1. Edit {home / CONFIG_DIR / 'show.yaml'} (title, language, hosts, voices, topics).")
    say(f"  2. Edit {home / CONFIG_DIR / 'sources.yaml'} (the feeds you want to follow).")
    say(f"  3. Run: uv run {engine} doctor")
    return 0


# --------------------------------------------------------------------------- #
# doctor
# --------------------------------------------------------------------------- #
def probe_feed(url: str, timeout: int = 12) -> tuple[bool, str]:
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except Exception as exc:  # noqa: BLE001 - the point is to report any failure
        return False, f"{type(exc).__name__}: {exc}"
    import feedparser

    parsed = feedparser.parse(raw)
    if parsed.bozo and not parsed.entries:
        return False, f"unreadable feed: {parsed.bozo_exception}"
    return True, f"{len(parsed.entries)} entries"


def command_doctor(args: argparse.Namespace) -> int:
    home = resolve_home(args.home)
    failures = 0
    say(f"Show: {home}")
    try:
        show = load_show(home)
        ok(f"config/show.yaml · {show['show']['title']!r} · {len(show['hosts'])} host(s)")
    except ConfigError as exc:
        fail(str(exc))
        return 1
    try:
        sources = load_sources(home)
        enabled = [source for source in sources["sources"] if source["enabled"]]
        projects = [project for project in sources["projects"] if project["enabled"]]
        if enabled or projects:
            ok(f"config/sources.yaml · {len(enabled)} feed(s), {len(projects)} project(s)")
        else:
            fail("config/sources.yaml has no enabled sources")
            failures += 1
    except ConfigError as exc:
        fail(str(exc))
        return 1

    show_data = load_yaml(home / CONFIG_DIR / "show.yaml")
    for key in unknown_keys(show_data, load_yaml(home / CONFIG_DIR / "sources.yaml")):
        warn(f"{key} is not a known key and is ignored (typo?)")
    for key, reason in RETIRED_KEYS.items():
        section, name = key.split(".", 1)
        if isinstance(show_data.get(section), dict) and name in show_data[section]:
            warn(f"show.yaml: `{key}` can be removed: {reason}")
    for entry in [*enabled, *projects]:
        if entry["topic"] not in show["topics"]:
            warn(
                f"{entry['id']} uses topic {entry['topic']!r}, which show.yaml does not declare; "
                "it gets weight 0.5 and has no topic quota, so it competes for the global slots"
            )

    for binary in ("ffmpeg", "ffprobe"):
        if shutil.which(binary):
            ok(f"{binary} on PATH")
        else:
            fail(f"{binary} not found; install ffmpeg")
            failures += 1

    provider = show["audio"]["provider"]
    if provider == "edge":
        try:
            import edge_tts  # noqa: F401

            ok("edge-tts available")
        except ImportError:
            fail("edge-tts is not installed (pip install edge-tts)")
            failures += 1
    elif provider == "command":
        ok(f"custom TTS command · {show['audio']['command'][0]}")
    else:
        env_name = show["audio"]["api_key_env"]
        if os.environ.get(env_name, "").strip():
            ok(f"{provider} · model {show['audio']['model']} · key in {env_name}")
        else:
            fail(f"{provider} needs an API key: set {env_name} in the environment")
            failures += 1

    for host in show["hosts"]:
        ok(f"host {host['name']} · voice {host['voice']}")

    now = datetime.now(timezone.utc)
    window = edition_window(home, show, now.astimezone().strftime("%Y-%m-%d"), now)
    if window["capped"]:
        warn(
            f"next window: {window['reason']}. Ask the user before collecting if they are "
            "here; a scheduled run goes ahead with the capped window"
        )
    else:
        ok(f"next window: {window['hours']:g} h, {window['reason']}")

    try:
        (home / OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
        probe = home / OUTPUT_DIR / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        ok(f"{home / OUTPUT_DIR} is writable")
    except OSError as exc:
        fail(f"output directory is not writable: {exc}")
        failures += 1

    free = shutil.disk_usage(home).free / (1024 * 1024)
    if free >= 200:
        ok(f"{free:.0f} MB free")
    else:
        fail(f"only {free:.0f} MB free; an episode needs a few dozen MB")
        failures += 1

    if not args.no_probe and enabled:
        # One dead feed is normal and does not stop an edition; all of them is a problem.
        down = 0
        for source in enabled:
            good, detail = probe_feed(source["url"])
            if good:
                ok(f"{source['id']} · {detail}")
            else:
                warn(f"{source['id']} · {detail}")
                down += 1
        if down == len(enabled):
            fail("no feed responded; check the network or the URLs")
            failures += 1

    say("")
    if failures:
        say(f"{failures} problem(s) found.")
        return 1
    say("Ready. Run `collect` for the first edition.")
    return 0


# --------------------------------------------------------------------------- #
# collect
# --------------------------------------------------------------------------- #
def fetch(url: str, tries: int = 3, timeout: int = 20) -> bytes:
    last: Exception | None = None
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except Exception as exc:  # noqa: BLE001 - retry any network failure
            last = exc
            if attempt + 1 < tries:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"{type(last).__name__}: {last}") from last


def edition_window(
    home: Path, show: dict[str, Any], edition: str, now: datetime, hours: float | None = None
) -> dict[str, Any]:
    """The collection window for `edition`, anchored on the last rendered episode."""
    last = last_collection(home, exclude=edition)
    window = collection_window(show["edition"], now, last[2] if last else None, hours)
    if last and not hours and show["edition"]["window"] == "since_last":
        window["since"] = {"edition": last[0], "number": last[1], "collected_at": iso(last[2])}
        if not window["capped"]:
            window["reason"] = (
                f"since episode #{last[1]} ({last[0]}), collected {iso(last[2])}, "
                f"plus {show['edition']['overlap_hours']:g} h overlap"
            )
    return window


def memory_note(story: dict[str, Any]) -> str:
    """Why a story's score was cooled down, for `collect`."""
    cooldown = story["cooldown"]
    return f"cooling down x{cooldown['factor']:g}: {', '.join(cooldown['reasons'])}"


def command_collect(args: argparse.Namespace) -> int:
    home = resolve_home(args.home)
    show = load_show(home)
    sources_config = load_sources(home)
    sources = [source for source in sources_config["sources"] if source["enabled"]]
    projects = [project for project in sources_config["projects"] if project["enabled"]]
    if not sources and not projects:
        raise ConfigError("no enabled sources: add feeds to config/sources.yaml")

    if args.target:
        show["edition"]["target_stories"] = args.target
    now = datetime.now(timezone.utc)
    edition = check_edition(args.date or now.astimezone().strftime("%Y-%m-%d"))
    window = edition_window(home, show, edition, now, args.hours)
    hours = window["hours"]
    # Scoring reads from the window whether age counts, and how fast.
    show["edition"]["decay"] = not window["anchored"]
    show["edition"]["half_life_hours"] = window["half_life_hours"]
    out_dir = home / DATA_DIR / edition
    # The ids in a script's [Sources: ...] lines are positions in selected.json, so a
    # new selection under a written script would silently point them at other stories.
    written = [
        path
        for path in (out_dir / "script.md", home / OUTPUT_DIR / f"{edition}.mp3")
        if path.exists()
    ]
    if written and not getattr(args, "force", False):
        raise ConfigError(
            f"edition {edition} already has {', '.join(str(path) for path in written)}. "
            "Its source ids refer to the current selection, so collecting again would "
            "point them at other stories. Use the existing selection, collect a new "
            "edition with --date, or pass --force and rewrite the script."
        )
    out_dir.mkdir(parents=True, exist_ok=True)

    socket.setdefaulttimeout(25)
    raw_items: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures: dict[concurrent.futures.Future[list[dict[str, Any]]], dict[str, Any]] = {}
        for source in sources:
            futures[pool.submit(lambda s=source: parse_feed(fetch(s["url"]), s, now, hours))] = source
        for project in projects:
            url = GITHUB_RELEASES.format(repo=project["repo"])
            futures[
                pool.submit(lambda p=project, u=url: parse_github_releases(fetch(u), p, now, hours))
            ] = project
        for future in concurrent.futures.as_completed(futures):
            config = futures[future]
            try:
                raw_items.extend(future.result())
            except Exception as exc:  # noqa: BLE001
                errors.append({"id": config["id"], "error": str(exc)[:200]})
                if not args.quiet:
                    print(f"  ! {config['name']}: {exc}", file=sys.stderr)

    by_url: dict[str, dict[str, Any]] = {}
    for item in raw_items:
        by_url.setdefault(item["url"], item)
    items = list(by_url.values())
    for item in items:
        score_item(item, show, now)
    vetoed = [item for item in items if item.get("vetoed")]
    items = [item for item in items if not item.get("vetoed")]
    # What the last episodes cited: the same article is dropped, the same story or
    # family cooled down (core.apply_memory).
    usable = len(items)
    history = recent_coverage(home, now, show["edition"]["memory_days"], exclude=edition)
    items, covered = drop_covered(items, history)
    clusters = apply_memory(cluster_items(items, show), history, show)
    quota_skips: Counter[str] = Counter()
    selected = select_stories(clusters, show, quota_skips)
    hint = quota_hint(selected, show, quota_skips)

    payload = {
        "edition": edition,
        "generated_at": iso(now),
        "window_hours": hours,
        "window": window,
        "stats": {
            "feeds": len(sources),
            "projects": len(projects),
            "items": usable,
            "vetoed": len(vetoed),
            "covered": len(covered),
            "errors": len(errors),
        },
        "errors": errors,
        "covered": [
            {key: item[key] for key in ("title", "url", "source_name", "covered_in")} for item in covered
        ],
        "clusters": clusters,
        "selected": selected,
    }
    (out_dir / "candidates.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "selected.json").write_text(
        json.dumps(
            {"edition": edition, "generated_at": iso(now), "window": window, "selected": selected},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    if args.quiet:
        say(str(out_dir / "selected.json"))
        return 0

    say(
        f"\nEdition {edition} · {hours:g} h window · {usable} items from "
        f"{len(sources)} feed(s) and {len(projects)} project(s)"
    )
    say(f"Window: {window['reason']}")
    if window["capped"]:
        warn("the window was capped: this episode does not cover the whole time since the last one")
    if errors:
        say(f"Sources down: {', '.join(error['id'] for error in errors)}")
    if vetoed:
        say(f"Vetoed: {len(vetoed)}")
    if covered:
        say(f"Already covered: {len(covered)}")
    if hint:
        warn(hint)
    say(f"\nSelection ({len(selected)} stories):\n")
    for index, story in enumerate(selected, 1):
        age = f"{story.get('age_hours', '?'):>5} h" if story.get("age_hours") is not None else "  n/a"
        extra = f" (+{len(story['sources']) - 1})" if len(story["sources"]) > 1 else ""
        say(f"{index:2}. [{story['score']:6.3f}] {story['topic']:<12} {age}  {story['title'][:76]}{extra}")
        say(f"     {story['source_name']} · {story['url']}")
        if story.get("cooldown"):
            say(f"     {memory_note(story)}")
    if args.show_all:
        chosen = {story["url"] for story in selected}
        rest = [cluster for cluster in clusters if cluster["url"] not in chosen]
        say(f"\nDropped ({len(rest)}):\n")
        for cluster in rest[:30]:
            say(f"  - [{cluster['score']:6.3f}] {cluster['topic']:<12} {cluster['title'][:80]}")
            if cluster.get("cooldown"):
                say(f"      {memory_note(cluster)}")
        if covered:
            say(f"\nAlready covered ({len(covered)}), the same article as an earlier episode:\n")
            for item in covered[:30]:
                say(f"  - #{item['covered_in'][0]['number']} {item['title'][:80]}")
    say(f"\nSaved to {out_dir}/")
    return 0


# --------------------------------------------------------------------------- #
# brief
# --------------------------------------------------------------------------- #
def latest_edition(home: Path) -> str:
    """The edition collected most recently, whatever its label.

    Sorting folder names would put a custom label such as `special` after every
    date, so the edition's own `generated_at` decides, with the file's modification
    time for files written without one.
    """

    def collected_at(path: Path) -> datetime:
        try:
            stamp = json.loads(path.read_text(encoding="utf-8")).get("generated_at")
            if stamp:
                return datetime.fromisoformat(stamp).astimezone(timezone.utc)
        except (OSError, ValueError, AttributeError):
            pass
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)

    found = list((home / DATA_DIR).glob("*/selected.json"))
    if not found:
        raise ConfigError("no editions in data/. Run `collect` first.")
    return max(found, key=lambda path: (collected_at(path), path.parent.name)).parent.name


def command_brief(args: argparse.Namespace) -> int:
    home = resolve_home(args.home)
    show = load_show(home)
    edition = check_edition(args.edition or latest_edition(home))
    edition_dir = home / DATA_DIR / edition
    payload = json.loads((edition_dir / "selected.json").read_text(encoding="utf-8"))
    selected = payload["selected"]
    extra_parts = []
    for extra_path in args.extra or []:
        path = Path(extra_path)
        if path.exists():
            extra_parts.append(path.read_text(encoding=TEXT_ENCODING).strip())
        else:
            warn(f"extra file not found: {extra_path}")
    brief = render_brief(show, edition, selected, "\n\n".join(extra_parts), payload.get("window"))
    target = edition_dir / "brief.md"
    target.write_text(brief, encoding="utf-8")
    say(str(target))
    return 0


# --------------------------------------------------------------------------- #
# check
# --------------------------------------------------------------------------- #
def command_check(args: argparse.Namespace) -> int:
    home = resolve_home(args.home)
    show = load_show(home)
    script = Path(args.script)
    if not script.exists():
        raise ConfigError(f"script not found: {script}")
    text = script.read_text(encoding=TEXT_ENCODING)
    edition = args.edition
    if args.sources:
        payload = json.loads(Path(args.sources).read_text(encoding=TEXT_ENCODING))
        sources = {int(key): value for key, value in payload.items()}
    else:
        edition = check_edition(
            args.edition
            or script_edition(split_frontmatter(text)[0], script, home / DATA_DIR)
            or latest_edition(home)
        )
        sources = load_source_map(home / DATA_DIR / edition)
    report = validate_script(text, show, sources, strict=args.strict, edition=edition)

    say(f"Script: {script}")
    say(
        f"Blocks: {len(report['blocks'])} · words: {report['words']} · "
        f"~{report['minutes']} min · sources cited: {len(report['used'])}"
    )
    metadata = report["meta"]
    if metadata.get("subtitle"):
        say(f"Subtitle: {metadata['subtitle']}")
    if report["warnings"]:
        say("\nWarnings:")
        for warning in report["warnings"]:
            say(f"  - {warning}")
    if report["errors"]:
        say("\nErrors:")
        for error in report["errors"]:
            say(f"  - {error}")
    if report["unused"]:
        say(f"\nSources not used (normal for filler): {report['unused']}")
    say("")
    if report["ok"]:
        say("OK: the script is ready.")
        return 0
    say("The script is not ready.")
    return 1


# --------------------------------------------------------------------------- #
# render
# --------------------------------------------------------------------------- #
def command_render(args: argparse.Namespace) -> int:
    from audio import render

    home = resolve_home(args.home)
    show = load_show(home)
    script = Path(args.script)
    if not script.exists():
        raise ConfigError(f"script not found: {script}")
    result = render(home, show, script, Path(args.out) if args.out else None, dry_run=args.dry_run)
    if result.get("dry_run"):
        return 0
    say("")
    say(f"Episode: {result['title']}")
    say(f"Audio:   {result['path']} ({result['duration'] / 60:.1f} min)")
    say(f"Sources: {result['sources']}")
    say("")
    say("Send the mp3 with your messaging tool, then the sources file as a separate message.")
    return 0


# --------------------------------------------------------------------------- #
# voices
# --------------------------------------------------------------------------- #
def command_voices(args: argparse.Namespace) -> int:
    try:
        import edge_tts
    except ImportError:
        raise ConfigError("edge-tts is not installed (pip install edge-tts)")
    voices = asyncio.run(edge_tts.list_voices())
    prefix = (args.locale or "").casefold()
    rows = [
        voice
        for voice in voices
        if not prefix
        or str(voice.get("Locale", "")).casefold().startswith(prefix)
        or prefix in str(voice.get("ShortName", "")).casefold()
    ]
    if not rows:
        say(f"No voices found for locale {args.locale!r}.")
        return 1
    say(f"{'ShortName':<32} {'Gender':<8} Locale")
    for voice in sorted(rows, key=lambda item: str(item.get("ShortName", ""))):
        say(f"{voice.get('ShortName', ''):<32} {voice.get('Gender', ''):<8} {voice.get('Locale', '')}")
    return 0


# --------------------------------------------------------------------------- #
# state
# --------------------------------------------------------------------------- #
def command_state(args: argparse.Namespace) -> int:
    home = resolve_home(args.home)
    ledger = load_ledger(home)
    if not ledger:
        say("No episodes yet.")
        return 0
    say(f"{'Edition':<12} Episode")
    for edition, number in sorted(ledger.items()):
        say(f"{edition:<12} #{number}")
    say(f"\nNext free number: #{max(ledger.values()) + 1}")
    return 0


# --------------------------------------------------------------------------- #
# Parser
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentpodcast",
        description="Turn RSS feeds into a personal podcast, written by an agent.",
    )
    parser.add_argument("--version", action="version", version=f"agentpodcast {VERSION}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="create a show directory from the templates")
    init.add_argument("--home", help="show directory (default: ~/Podcasts/my-show)")
    init.add_argument("--force", action="store_true", help="overwrite existing files, including config")
    init.add_argument("--update", action="store_true", help="refresh the show's scripts; leave config untouched")
    init.set_defaults(func=command_init)

    doctor = subparsers.add_parser("doctor", help="check the show before running an edition")
    doctor.add_argument("--home")
    doctor.add_argument("--no-probe", action="store_true", help="do not fetch the feeds")
    doctor.set_defaults(func=command_doctor)

    collect = subparsers.add_parser("collect", help="fetch and select stories")
    collect.add_argument("--home")
    collect.add_argument("--hours", type=float, help="freshness window in hours")
    collect.add_argument("--target", type=int, help="number of stories to select")
    collect.add_argument("--date", help="edition label (YYYY-MM-DD, default: today)")
    collect.add_argument("--show-all", action="store_true", help="also print dropped stories")
    collect.add_argument("--quiet", action="store_true", help="only print the output path")
    collect.add_argument(
        "--force",
        action="store_true",
        help="replace the selection even if the edition already has a script or an mp3",
    )
    collect.set_defaults(func=command_collect)

    brief = subparsers.add_parser("brief", help="write the dossier for the writer")
    brief.add_argument("--home")
    brief.add_argument("--edition")
    brief.add_argument("--extra", action="append", help="markdown file with extra context (repeatable)")
    brief.set_defaults(func=command_brief)

    check = subparsers.add_parser("check", help="validate a script before rendering")
    check.add_argument("script")
    check.add_argument("--home")
    check.add_argument("--edition")
    check.add_argument("--sources", help="custom JSON map of source id to story")
    check.add_argument("--strict", action="store_true", help="warnings also fail")
    check.set_defaults(func=command_check)

    render = subparsers.add_parser("render", help="synthesise and assemble the mp3")
    render.add_argument("script")
    render.add_argument("--home")
    render.add_argument("--out")
    render.add_argument("--dry-run", action="store_true", help="list segments without synthesising")
    render.set_defaults(func=command_render)

    voices = subparsers.add_parser("voices", help="list Edge voices for a locale")
    voices.add_argument("--locale", help="locale prefix, e.g. en-GB or de")
    voices.set_defaults(func=command_voices)

    state = subparsers.add_parser("state", help="show the episode ledger")
    state.add_argument("--home")
    state.set_defaults(func=command_state)

    return parser


def main(argv: list[str] | None = None) -> int:
    # Redirected Windows streams can default to a legacy code page.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=stream.errors)

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ConfigError, ScriptError, RuntimeError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
