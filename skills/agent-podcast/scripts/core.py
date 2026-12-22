"""Core logic for Agent Podcast.

Everything here is deterministic: configuration, feed parsing, scoring,
clustering, selection, the dossier, the script format and its checks.
No model is called from this module.
"""

from __future__ import annotations

import html
import json
import math
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import unquote

import feedparser
import yaml

VERSION = "0.3.0"

CONFIG_DIR = "config"
DATA_DIR = "data"
OUTPUT_DIR = "output"
STATE_DIR = "state"
CACHE_DIR = "cache"

# Encoding for files a person or the agent edits (config, scripts, extra context).
# "utf-8-sig" also reads plain UTF-8 and drops the byte order mark some editors add,
# which would otherwise hide a YAML frontmatter or a first key.
TEXT_ENCODING = "utf-8-sig"

DEFAULT_HALF_LIFE_HOURS = 18.0
DEFAULT_UNDATED_PENALTY = 0.5
# The collection window (see `collection_window`).
WINDOW_MODES = ("since_last", "fixed")
DEFAULT_WINDOW_HOURS = 36.0  # the first episode's window, and the whole window in `fixed` mode
DEFAULT_OVERLAP_HOURS = 12.0
DEFAULT_MAX_WINDOW_HOURS = 168.0
FUTURE_TOLERANCE_HOURS = 2.0
CLUSTER_THRESHOLD = 0.55
# Memory of covered stories (state/covered.json, see `recent_coverage`).
DEFAULT_MEMORY_DAYS = 7
MAX_MEMORY_DAYS = 365
DEFAULT_REPEAT_PENALTY = 0.5
# A candidate is the same story as a covered one when their headlines pass
# CLUSTER_THRESHOLD, or the names and figures in their headlines and summaries
# overlap this much, with at least MEMORY_MIN_SHARED in common (see `_same_story`).
MEMORY_THRESHOLD = 0.4
MEMORY_MIN_SHARED = 2
# The cool-down counts how many of the last episodes carried a story or its family.
COOLDOWN_EPISODES = 3

TTS_PROVIDERS = ("edge", "openai", "elevenlabs", "gemini", "command")
TTS_DEFAULTS = {
    "edge": {"model": "", "api_key_env": "", "base_url": ""},
    "openai": {
        "model": "gpt-4o-mini-tts",
        "api_key_env": "OPENAI_API_KEY",
        "base_url": "https://api.openai.com/v1",
    },
    "elevenlabs": {
        "model": "eleven_multilingual_v2",
        "api_key_env": "ELEVENLABS_API_KEY",
        "base_url": "https://api.elevenlabs.io/v1",
    },
    "gemini": {
        "model": "gemini-3.8-flash-tts",
        "api_key_env": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
    },
    "command": {"model": "", "api_key_env": "", "base_url": ""},
}

# A compact multilingual stop list. It is not a language model: it only keeps
# common glue words out of the title-similarity score, whatever the show language.
STOPWORDS = {
    "the", "and", "for", "with", "from", "this", "that", "has", "have", "will",
    "are", "was", "were", "its", "his", "her", "their", "after", "over", "into",
    "than", "how", "why", "what", "who", "new", "says", "said", "about",
    "los", "las", "una", "unos", "unas", "del", "para", "que", "por", "con",
    "como", "mas", "pero", "sus", "este", "esta", "estos", "estas", "sobre",
    "entre", "cuando", "onde", "dos", "das", "uma", "não", "nao", "com", "para",
    "les", "des", "une", "dans", "pour", "avec", "sur", "pas", "plus", "aux",
    "degli", "della", "delle", "con", "per", "che", "non", "una", "del",
    "der", "die", "das", "und", "mit", "von", "für", "fur", "ist", "sind",
    "nicht", "auf", "ein", "eine", "einer", "auch", "nach", "bei",
}

TRACKING_KEYS = re.compile(
    r"^(utm_[a-z]+|fbclid|gclid|mc_cid|mc_eid|igshid|ref_src|ref_url|at_medium|at_campaign)$",
    re.I,
)
TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")
ENTITY_RE = re.compile(r"&[a-zA-Z]+;|&#\d+;")
WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
FIGURE_RE = re.compile(
    r"(?<![\w.])"
    r"(?P<num>\d{1,3}(?:[.,\s']\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
    r"(?P<unit>\s?%|\s?(?:percent|per\s?cent|million|billion|thousand)\b|(?:bn|m|k)\b)?",
    re.I,
)
SENTENCE_RE = re.compile(r"(?<=[.!?:;])\s+")
SALIENT_WORD_RE = re.compile(r"[^\W_]+(?:[.,'’-][^\W_]+)*", re.UNICODE)
POSSESSIVE_RE = re.compile(r"['’]")
YEAR_RE = re.compile(r"^(?:19|20)\d\d$")
NUMBER_RE = re.compile(r"^\d+(?:[.,']\d+)*$")
SCALED_NUMBER_RE = re.compile(r"^(\d+(?:[.,]\d+)*)(bn|m|k)$", re.I)
SCALE_WORDS = {"thousand": "thousand", "million": "million", "billion": "billion", "millones": "million"}
# Capitalised words that name nothing in particular: days, months, honorifics and the
# institutions every political story mentions. Compared without accents.
COMMON_NAMES = {
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
    "lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo",
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
    "septiembre", "setiembre", "octubre", "noviembre", "diciembre",
    "mr", "mrs", "ms", "dr", "sr", "sra", "don", "dona",
    "government", "gobierno", "minister", "ministers", "ministry", "ministro", "ministra",
    "ministros", "ministerio", "council", "consejo", "cabinet", "congress", "congreso",
    "senate", "senado", "parliament", "parlamento", "court", "tribunal", "supremo",
    "supreme", "president", "presidente", "presidenta", "state", "estado",
    "but", "now", "today", "here", "hoy", "pero", "tras", "segun", "aunque", "ademas",
}
# An edition names a folder in data/, output/ and cache/: a date or a plain slug,
# never a path.
EDITION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{0,63}$")


SHOW_KEYS: dict[str, set[str] | None] = {
    "version": None,
    "show": {"title", "language", "timezone", "target_words", "style"},
    "edition": {
        "window", "window_hours", "overlap_hours", "max_window_hours", "half_life_hours",
        "target_stories", "max_per_source", "memory_days", "repeat_penalty",
    },
    "hosts": {"name", "voice", "rate", "pitch", "brief"},
    "topics": None,
    "scoring": {
        "impact_words", "impact_step", "impact_cap", "interest_step", "interest_cap",
        "corroboration_step", "corroboration_cap", "penalties", "vetoes",
        "families",
    },
    "audio": {
        "provider", "model", "api_key_env", "base_url", "voice_settings", "command",
        "line_pause_ms", "block_pause_ms", "loudness", "replacements",
    },
}
# Keys a published version accepted and a later one no longer uses, as
# "section.key": "why". doctor explains them instead of calling them typos.
# Nothing has been published yet, so it is empty.
RETIRED_KEYS: dict[str, str] = {}
SOURCE_KEYS = {"id", "name", "url", "topic", "weight", "enabled", "exclude", "url_exclude"}
PROJECT_KEYS = {"id", "name", "repo", "topic", "weight", "enabled", "stable_only", "max_age_days"}


class ConfigError(ValueError):
    """A configuration file is missing something or has a wrong type."""


class FeedError(RuntimeError):
    """A feed could not be fetched or parsed."""


# --------------------------------------------------------------------------- #
# Files and configuration
# --------------------------------------------------------------------------- #
def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"missing file: {path}")
    try:
        with path.open(encoding=TEXT_ENCODING) as fh:
            data = yaml.safe_load(fh) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: the top level must be a mapping")
    return data


def _require(mapping: dict[str, Any], key: str, where: str) -> Any:
    if key not in mapping or mapping[key] in (None, ""):
        raise ConfigError(f"{where}: missing `{key}`")
    return mapping[key]


def _as_str(value: Any, where: str, default: str | None = None) -> str:
    if value is None:
        if default is None:
            raise ConfigError(f"{where}: expected a string")
        return default
    if not isinstance(value, str):
        raise ConfigError(f"{where}: expected a string, got {type(value).__name__}")
    return value


def _as_int(value: Any, where: str, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{where}: expected an integer, got {value!r}") from exc


def _as_float(value: Any, where: str, default: float) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{where}: expected a number, got {value!r}") from exc


BOOL_STRINGS = {"true": True, "yes": True, "on": True, "false": False, "no": False, "off": False}


def _as_bool(value: Any, where: str, default: bool) -> bool:
    """A real boolean. A quoted `"false"` is read as false, not as a non-empty string."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().casefold() in BOOL_STRINGS:
        return BOOL_STRINGS[value.strip().casefold()]
    raise ConfigError(f"{where}: expected true or false, got {value!r}")


def _as_words(value: Any, where: str) -> list[str]:
    """A list of words or phrases. A bare string is an error, not a list of characters."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ConfigError(
            f'{where}: must be a list, e.g. ["word", "a phrase"], got {type(value).__name__}'
        )
    words: list[str] = []
    for entry in value:
        if isinstance(entry, (dict, list)):
            raise ConfigError(f"{where}: each entry must be a word or phrase, got {entry!r}")
        word = str(entry).strip()
        if word:
            words.append(word)
    return words


def unknown_keys(show_data: dict[str, Any], sources_data: dict[str, Any]) -> list[str]:
    """Keys the engine does not read. Usually a typo; `doctor` reports them."""
    found: list[str] = []
    for key, value in show_data.items():
        if key not in SHOW_KEYS:
            found.append(f"show.yaml: `{key}`")
            continue
        allowed = SHOW_KEYS[key]
        entries = value if isinstance(value, list) else [value]
        for entry in entries:
            if allowed is None or not isinstance(entry, dict):
                continue
            found += [f"show.yaml: `{key}.{name}`" for name in entry if name not in allowed]
    for section, allowed in (("sources", SOURCE_KEYS), ("projects", PROJECT_KEYS)):
        for entry in sources_data.get(section) or []:
            if isinstance(entry, dict):
                found += [f"sources.yaml: `{section}.{name}`" for name in entry if name not in allowed]
    for key in sources_data:
        if key not in {"sources", "projects"}:
            found.append(f"sources.yaml: `{key}`")
    return sorted(set(found))


def _speaker_token(name: str) -> bool:
    return (
        1 <= len(name) <= 24
        and name[0].isalpha()
        and all(
            char.isalpha() or char.isdecimal() or char in "-_" or unicodedata.category(char).startswith("M")
            for char in name[1:]
        )
    )


def validate_show(data: dict[str, Any]) -> dict[str, Any]:
    """Normalise show.yaml and fail with an actionable message."""
    show_raw = data.get("show")
    if not isinstance(show_raw, dict):
        raise ConfigError("show.yaml: missing the `show:` block")
    title = _as_str(_require(show_raw, "title", "show"), "show.title").strip()
    if not title:
        raise ConfigError("show.title: cannot be empty")
    language = _as_str(show_raw.get("language"), "show.language", "en").strip()
    if not language:
        raise ConfigError("show.language: cannot be empty")

    edition_raw = data.get("edition") or {}
    if not isinstance(edition_raw, dict):
        raise ConfigError("show.yaml: `edition:` must be a mapping")
    window_mode = _as_str(edition_raw.get("window"), "edition.window", "since_last").strip()
    if window_mode not in WINDOW_MODES:
        raise ConfigError("edition.window: use `since_last` or `fixed`")
    window_hours = _as_float(
        edition_raw.get("window_hours"), "edition.window_hours", DEFAULT_WINDOW_HOURS
    )
    if window_hours <= 0:
        raise ConfigError("edition.window_hours: must be greater than 0")
    overlap_hours = _as_float(
        edition_raw.get("overlap_hours"), "edition.overlap_hours", DEFAULT_OVERLAP_HOURS
    )
    if overlap_hours < 0:
        raise ConfigError("edition.overlap_hours: cannot be negative")
    max_window_hours = _as_float(
        edition_raw.get("max_window_hours"), "edition.max_window_hours", DEFAULT_MAX_WINDOW_HOURS
    )
    if max_window_hours <= 0:
        raise ConfigError("edition.max_window_hours: must be greater than 0")
    # Left as None when unset: the default is half the window (`collection_window`).
    half_life_hours = (
        None
        if edition_raw.get("half_life_hours") is None
        else _as_float(edition_raw.get("half_life_hours"), "edition.half_life_hours", 0.0)
    )
    if half_life_hours is not None and half_life_hours <= 0:
        raise ConfigError("edition.half_life_hours: must be greater than 0")
    target_stories = _as_int(edition_raw.get("target_stories"), "edition.target_stories", 8)
    if target_stories < 1:
        raise ConfigError("edition.target_stories: must be at least 1")
    max_per_source = _as_int(edition_raw.get("max_per_source"), "edition.max_per_source", 2)
    if max_per_source < 1:
        raise ConfigError("edition.max_per_source: must be at least 1")
    memory_days = _as_float(edition_raw.get("memory_days"), "edition.memory_days", DEFAULT_MEMORY_DAYS)
    if not 0 <= memory_days <= MAX_MEMORY_DAYS:
        raise ConfigError(
            f"edition.memory_days: use 0 (no memory) to {MAX_MEMORY_DAYS} days, got {memory_days:g}"
        )
    repeat_penalty = _as_float(
        edition_raw.get("repeat_penalty"), "edition.repeat_penalty", DEFAULT_REPEAT_PENALTY
    )
    if not 0 < repeat_penalty <= 1:
        raise ConfigError("edition.repeat_penalty: must be greater than 0 and at most 1")

    hosts_raw = data.get("hosts")
    if not isinstance(hosts_raw, list) or not hosts_raw:
        raise ConfigError("show.yaml: `hosts:` must contain at least one host")
    if len(hosts_raw) > 3:
        raise ConfigError("show.yaml: at most three hosts are supported")
    hosts: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for index, host in enumerate(hosts_raw, 1):
        where = f"hosts[{index}]"
        if not isinstance(host, dict):
            raise ConfigError(f"{where}: must be a mapping")
        name = _as_str(_require(host, "name", where), f"{where}.name").strip()
        name = unicodedata.normalize("NFC", name)
        if not _speaker_token(name):
            raise ConfigError(
                f"{where}.name: use one word of up to 24 characters starting with a letter, "
                "followed by letters, combining marks, digits, `-` or `_` "
                f"(it becomes the script label), got {name!r}"
            )
        if name.casefold() in seen_names:
            raise ConfigError(f"{where}.name: duplicate host name {name!r}")
        seen_names.add(name.casefold())
        voice = _as_str(_require(host, "voice", where), f"{where}.voice").strip()
        hosts.append(
            {
                "name": name,
                "voice": voice,
                "rate": _as_str(host.get("rate"), f"{where}.rate", "+0%"),
                "pitch": _as_str(host.get("pitch"), f"{where}.pitch", "+0Hz"),
                "brief": _as_str(host.get("brief"), f"{where}.brief", "").strip(),
            }
        )

    topics_raw = data.get("topics") or {}
    if not isinstance(topics_raw, dict) or not topics_raw:
        raise ConfigError("show.yaml: `topics:` must define at least one topic")
    topics: dict[str, dict[str, Any]] = {}
    for name, cfg in topics_raw.items():
        if not isinstance(cfg, dict):
            raise ConfigError(f"topics.{name}: must be a mapping")
        topics[str(name)] = {
            "weight": _as_float(cfg.get("weight"), f"topics.{name}.weight", 0.5),
            "quota": _as_int(cfg.get("quota"), f"topics.{name}.quota", target_stories),
            "keywords": _as_words(cfg.get("keywords"), f"topics.{name}.keywords"),
        }

    scoring_raw = data.get("scoring") or {}
    if not isinstance(scoring_raw, dict):
        raise ConfigError("show.yaml: `scoring:` must be a mapping")
    penalties_raw = scoring_raw.get("penalties") or []
    if not isinstance(penalties_raw, list):
        raise ConfigError("scoring.penalties: must be a list")
    penalties = []
    for index, rule in enumerate(penalties_raw, 1):
        where = f"scoring.penalties[{index}]"
        if not isinstance(rule, dict):
            raise ConfigError(f"{where}: must be a mapping with `words` and `factor`")
        penalties.append(
            {
                "words": _as_words(rule.get("words"), f"{where}.words"),
                "factor": _as_float(rule.get("factor"), f"{where}.factor", 1.0),
            }
        )
    families_raw = scoring_raw.get("families") or []
    if not isinstance(families_raw, list):
        raise ConfigError("scoring.families: must be a list")
    families = []
    for index, family in enumerate(families_raw, 1):
        where = f"scoring.families[{index}]"
        if not isinstance(family, dict):
            raise ConfigError(f"{where}: must be a mapping with `name`, `words` and `max`")
        family_max = _as_int(family.get("max"), f"{where}.max", 1)
        if family_max < 1:
            raise ConfigError(f"{where}.max: must be at least 1")
        families.append(
            {
                "name": _as_str(_require(family, "name", where), f"{where}.name").strip(),
                "words": _as_words(family.get("words"), f"{where}.words"),
                "max": family_max,
            }
        )
    scoring = {
        "impact_words": _as_words(scoring_raw.get("impact_words"), "scoring.impact_words"),
        "impact_step": _as_float(scoring_raw.get("impact_step"), "scoring.impact_step", 0.25),
        "impact_cap": _as_float(scoring_raw.get("impact_cap"), "scoring.impact_cap", 1.8),
        "interest_step": _as_float(scoring_raw.get("interest_step"), "scoring.interest_step", 0.3),
        "interest_cap": _as_float(scoring_raw.get("interest_cap"), "scoring.interest_cap", 2.2),
        "corroboration_step": _as_float(
            scoring_raw.get("corroboration_step"), "scoring.corroboration_step", 0.15
        ),
        "corroboration_cap": _as_float(
            scoring_raw.get("corroboration_cap"), "scoring.corroboration_cap", 1.45
        ),
        "penalties": penalties,
        "families": families,
        "vetoes": _as_words(scoring_raw.get("vetoes"), "scoring.vetoes"),
    }

    audio_raw = data.get("audio") or {}
    if not isinstance(audio_raw, dict):
        raise ConfigError("show.yaml: `audio:` must be a mapping")
    provider = _as_str(audio_raw.get("provider"), "audio.provider", "edge").strip().lower()
    if provider not in TTS_PROVIDERS:
        raise ConfigError(
            "audio.provider: use `edge`, `openai`, `elevenlabs`, `gemini` or `command`"
        )
    defaults = TTS_DEFAULTS[provider]
    model = _as_str(audio_raw.get("model"), "audio.model", defaults["model"]).strip()
    api_key_env = _as_str(
        audio_raw.get("api_key_env"), "audio.api_key_env", defaults["api_key_env"]
    ).strip()
    base_url = _as_str(audio_raw.get("base_url"), "audio.base_url", defaults["base_url"]).strip()
    voice_settings = audio_raw.get("voice_settings") or {}
    if not isinstance(voice_settings, dict):
        raise ConfigError("audio.voice_settings: must be a mapping")
    replacements = audio_raw.get("replacements") or {}
    if not isinstance(replacements, dict):
        raise ConfigError("audio.replacements: must be a mapping of text to replacement")
    command = audio_raw.get("command") or []
    if provider == "command":
        if not isinstance(command, list) or not command:
            raise ConfigError(
                "audio.command: with provider `command`, give an argv list such as "
                '["say", "-v", "{voice}", "-o", "{out}", "{text}"]'
            )
        command = [str(part) for part in command]
    else:
        command = []
    if provider not in {"edge", "command"} and not base_url:
        raise ConfigError(f"audio.base_url: {provider} needs an API endpoint")
    if provider not in {"edge", "command"} and not api_key_env:
        raise ConfigError(f"audio.api_key_env: {provider} needs the name of an environment variable")

    return {
        "version": _as_int(data.get("version"), "version", 1),
        "show": {
            "title": title,
            "language": language,
            "timezone": _as_str(show_raw.get("timezone"), "show.timezone", "UTC"),
            "target_words": _as_int(show_raw.get("target_words"), "show.target_words", 1500),
            "style": _as_str(show_raw.get("style"), "show.style", "").strip(),
        },
        "edition": {
            "window": window_mode,
            "window_hours": window_hours,
            "overlap_hours": overlap_hours,
            "max_window_hours": max_window_hours,
            "half_life_hours": half_life_hours,
            "target_stories": target_stories,
            "max_per_source": max_per_source,
            "memory_days": memory_days,
            "repeat_penalty": repeat_penalty,
        },
        "hosts": hosts,
        "topics": topics,
        "scoring": scoring,
        "audio": {
            "provider": provider,
            "model": model,
            "api_key_env": api_key_env,
            "base_url": base_url,
            "voice_settings": voice_settings,
            "command": command,
            "line_pause_ms": _as_int(audio_raw.get("line_pause_ms"), "audio.line_pause_ms", 420),
            "block_pause_ms": _as_int(audio_raw.get("block_pause_ms"), "audio.block_pause_ms", 1000),
            "loudness": _as_float(audio_raw.get("loudness"), "audio.loudness", -16.0),
            "replacements": {str(key): str(value) for key, value in replacements.items()},
        },
    }


def load_show(home: Path) -> dict[str, Any]:
    return validate_show(load_yaml(home / CONFIG_DIR / "show.yaml"))


def validate_sources(data: dict[str, Any]) -> dict[str, Any]:
    sources = data.get("sources") or []
    projects = data.get("projects") or []
    if not isinstance(sources, list) or not isinstance(projects, list):
        raise ConfigError("sources.yaml: `sources` and `projects` must be lists")
    clean_sources = []
    seen_ids: set[str] = set()
    for index, source in enumerate(sources, 1):
        where = f"sources[{index}]"
        if not isinstance(source, dict):
            raise ConfigError(f"{where}: must be a mapping")
        source_id = _as_str(_require(source, "id", where), f"{where}.id").strip()
        if source_id in seen_ids:
            raise ConfigError(f"{where}.id: duplicate id {source_id!r}")
        seen_ids.add(source_id)
        clean_sources.append(
            {
                "id": source_id,
                "name": _as_str(source.get("name"), f"{where}.name", source_id).strip(),
                "url": _as_str(_require(source, "url", where), f"{where}.url").strip(),
                "topic": _as_str(_require(source, "topic", where), f"{where}.topic").strip(),
                "weight": _as_float(source.get("weight"), f"{where}.weight", 1.0),
                "enabled": _as_bool(source.get("enabled"), f"{where}.enabled", True),
                "exclude": _as_words(source.get("exclude"), f"{where}.exclude"),
                "url_exclude": _as_words(source.get("url_exclude"), f"{where}.url_exclude"),
            }
        )
    clean_projects = []
    for index, project in enumerate(projects, 1):
        where = f"projects[{index}]"
        if not isinstance(project, dict):
            raise ConfigError(f"{where}: must be a mapping")
        repo = _as_str(_require(project, "repo", where), f"{where}.repo").strip()
        repo_id = _as_str(project.get("id"), f"{where}.id", repo.replace("/", "-"))
        clean_projects.append(
            {
                "id": repo_id,
                "name": _as_str(project.get("name"), f"{where}.name", repo),
                "repo": repo,
                "topic": _as_str(_require(project, "topic", where), f"{where}.topic").strip(),
                "weight": _as_float(project.get("weight"), f"{where}.weight", 1.0),
                "enabled": _as_bool(project.get("enabled"), f"{where}.enabled", True),
                "stable_only": _as_bool(project.get("stable_only"), f"{where}.stable_only", True),
                "max_age_days": (
                    None
                    if project.get("max_age_days") is None
                    else _as_int(project.get("max_age_days"), f"{where}.max_age_days", 0)
                ),
            }
        )
    return {"sources": clean_sources, "projects": clean_projects}


def load_sources(home: Path) -> dict[str, Any]:
    return validate_sources(load_yaml(home / CONFIG_DIR / "sources.yaml"))


# --------------------------------------------------------------------------- #
# Text
# --------------------------------------------------------------------------- #
def clean_html(raw: str | None, limit: int = 600) -> str:
    """Strip tags and entities, collapse whitespace and cut on a word boundary."""
    if not raw:
        return ""
    text = TAG_RE.sub(" ", raw)
    text = html.unescape(html.unescape(text))
    text = ENTITY_RE.sub(" ", text)
    text = SPACE_RE.sub(" ", text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "..."
    return text


def fold(text: str) -> str:
    """Case-fold and normalise compatibility forms without dropping accents."""
    return unicodedata.normalize("NFKC", text).casefold()


def strip_accents(text: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFD", text) if unicodedata.category(char) != "Mn"
    )


def tokens(text: str) -> set[str]:
    """Word tokens, with character bigrams for scripts that do not use spaces."""
    folded = fold(text)
    words = [word for word in WORD_RE.findall(folded) if len(word) > 2 and word not in STOPWORDS]
    result = set(words)
    if len(words) < 3:
        compact = SPACE_RE.sub("", folded)
        if len(compact) >= 6:
            result.update(compact[index : index + 2] for index in range(len(compact) - 1))
    return result


# Planning rate for spoken scripts, and how Chinese and Japanese count towards it.
# Those languages are written without spaces, so their characters are counted instead:
# speech runs at roughly 300 characters a minute, two characters per 150-wpm "word".
WORDS_PER_MINUTE = 150
CJK_CHARS_PER_WORD = 2
CJK_CHAR_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿]")


def count_words(text: str) -> int:
    """Spoken words in a line: space-separated words plus Chinese/Japanese characters / 2.

    Korean uses spaces between words, so it is counted like any other language.
    Tokens with no letters or digits (a dash, CJK punctuation) are not words.
    """
    cjk = len(CJK_CHAR_RE.findall(text))
    rest = CJK_CHAR_RE.sub(" ", text)
    spaced = sum(1 for token in rest.split() if WORD_RE.search(token))
    return spaced + math.ceil(cjk / CJK_CHARS_PER_WORD)


def matches(text: str, phrase: str) -> bool:
    """Whole-word match, case- and accent-insensitive. Substring for CJK."""
    haystack = strip_accents(fold(text))
    needle = strip_accents(fold(phrase)).strip()
    if not needle:
        return False
    if re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", needle):
        return needle in haystack
    return re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", haystack) is not None


def canonical_url(url: str) -> str:
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    url = (url or "").strip()
    parts = urlsplit(url)
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not TRACKING_KEYS.match(key)
    ]
    path = parts.path
    if path.endswith("/") and path != "/":
        path = path[:-1]
    return urlunsplit((parts.scheme, parts.netloc, path, urlencode(query, doseq=True), ""))


def parse_date(entry: Any) -> datetime | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        value = entry.get(key)
        if value:
            try:
                return datetime(*value[:6], tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
    # feedparser could not read the string: try RFC 822 and ISO 8601 ourselves.
    from email.utils import parsedate_to_datetime

    for key in ("published", "updated", "created"):
        value = str(entry.get(key) or "").strip()
        if not value:
            continue
        for parser in (parsedate_to_datetime, lambda text: datetime.fromisoformat(text.replace("Z", "+00:00"))):
            try:
                parsed = parser(value)
            except (TypeError, ValueError, OverflowError, IndexError):
                continue
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
    return None


URL_DATE_RE = re.compile(
    r"(?<!\d)(?P<year>20\d\d)(?P<sep>[/-])(?P<month>0[1-9]|1[0-2])(?P=sep)(?P<day>0[1-9]|[12]\d|3[01])(?!\d)"
)


def date_from_url(url: str, now: datetime) -> datetime | None:
    """The publication day many news sites put in the path (`/2026/11/27/`, `/2026-11-27/`).

    Only a full date counts; a year and month alone are too vague for a window of
    hours. The time of day is unknown, so it is taken as midday UTC, and never later
    than `now` (a site in an earlier time zone may already be on tomorrow's date).
    """
    from urllib.parse import urlsplit

    match = URL_DATE_RE.search(urlsplit(url).path)
    if not match:
        return None
    try:
        day = datetime(
            int(match.group("year")), int(match.group("month")), int(match.group("day")), 12,
            tzinfo=timezone.utc,
        )
    except ValueError:  # 2026-02-30
        return None
    if day.date() > (now + timedelta(days=1)).date():
        return None
    return min(day, now)


def entry_date(entry: Any, url: str, now: datetime) -> datetime | None:
    """The most reliable publication date for a feed entry, or None if there is none.

    The entry's own dates come first; a date far in the future is not trusted. Then
    the date in the URL. An entry without a reliable date is dropped by the caller,
    so an old story with no date cannot slip into every edition.
    """
    return plausible_date(parse_date(entry), now) or date_from_url(url, now)


def plausible_date(published: datetime | None, now: datetime) -> datetime | None:
    """The date, or None when it lies in the future beyond a small tolerance.

    A future date (a wrong clock, an event listing, a scheduled post) would otherwise
    keep full freshness until it passes, possibly for weeks, so it is not trusted.
    The tolerance absorbs ordinary clock skew between servers.
    """
    if published is not None and published > now + timedelta(hours=FUTURE_TOLERANCE_HOURS):
        return None
    return published


def iso(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds") if value else None


def slugify(value: str) -> str:
    value = fold(value)
    value = "".join(char if char.isalnum() else "-" for char in value)
    value = re.sub(r"-+", "-", value).strip("-")
    return value or "episode"


# --------------------------------------------------------------------------- #
# Feeds
# --------------------------------------------------------------------------- #
def entry_summary(entry: Any) -> str:
    for key in ("summary", "description"):
        if entry.get(key):
            return clean_html(str(entry.get(key)))
    content = entry.get("content")
    if content:
        try:
            return clean_html(str(content[0].get("value", "")))
        except (IndexError, AttributeError):
            pass
    return ""


def entry_link(entry: Any) -> str:
    link = entry.get("link")
    if not link:
        links = entry.get("links") or [{}]
        link = links[0].get("href", "")
    return canonical_url(str(link or ""))


def parse_feed(
    raw: bytes,
    source: dict[str, Any],
    now: datetime,
    window_hours: float,
) -> list[dict[str, Any]]:
    """Parse one feed and return the items that survive the source filters."""
    parsed = feedparser.parse(raw)
    if parsed.bozo and not parsed.entries:
        raise FeedError(f"unreadable feed: {parsed.bozo_exception}")
    excludes = [str(word) for word in source.get("exclude", []) if str(word).strip()]
    url_excludes = [str(word).casefold() for word in source.get("url_exclude", [])]
    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for entry in parsed.entries:
        title = clean_html(str(entry.get("title", "")), limit=300)
        publisher = entry.get("source", {}).get("title")
        if publisher:
            suffix = f" - {clean_html(str(publisher), limit=300)}"
            if title.casefold().endswith(suffix.casefold()):
                title = title[: -len(suffix)].rstrip()
        if not title:
            continue
        url = entry_link(entry)
        if not url or url in seen_urls:
            continue
        if any(fragment in url.casefold() for fragment in url_excludes):
            continue
        seen_urls.add(url)
        summary = entry_summary(entry)
        if any(matches(f"{title} {summary}", word) for word in excludes):
            continue
        published = entry_date(entry, url, now)
        if published is None or (now - published).total_seconds() / 3600.0 > window_hours:
            continue
        items.append(
            {
                "title": title,
                "url": url,
                "summary": summary,
                "ts": iso(published),
                "source_id": source["id"],
                "source_name": source["name"],
                "source_weight": float(source.get("weight", 1.0)),
                "topic": source.get("topic", "news"),
                "kind": "rss",
            }
        )
    return items


# A pre-release marker as its own token, with an optional number: `rc`, `rc0`,
# `-rc.1`, `beta2`, `Alpha 3`, `1.0rc1`. Not inside other words (`search`, `alphabet`).
PRERELEASE_RE = re.compile(
    r"pre-?release|(?<![a-z])(?:alpha|beta|rc|nightly|snapshot)(?:[._-]?\d+)?(?![a-z])",
    re.I,
)


def is_prerelease(title: str, link: str = "") -> bool:
    """True when the release title or the tag in its link looks like a pre-release.

    GitHub's releases feed uses the release name as the title, which can drop the
    suffix the tag has (`v0.40.20` for the tag `v0.40.20-rc0`), so the tag is checked too.
    """
    tag = ""
    if "/releases/tag/" in link:
        tag = unquote(link.split("/releases/tag/", 1)[1].split("?", 1)[0].split("#", 1)[0])
    return bool(PRERELEASE_RE.search(title) or (tag and PRERELEASE_RE.search(tag)))


def parse_github_releases(
    raw: bytes,
    project: dict[str, Any],
    now: datetime,
    window_hours: float,
) -> list[dict[str, Any]]:
    parsed = feedparser.parse(raw)
    if not parsed.entries:
        return []
    max_age = window_hours
    if project.get("max_age_days"):
        max_age = min(float(project["max_age_days"]) * 24, window_hours)
    stable_only = bool(project.get("stable_only", True))
    items: list[dict[str, Any]] = []
    for entry in parsed.entries[:5]:
        title = clean_html(str(entry.get("title", "")), limit=200)
        if not title or (stable_only and is_prerelease(title, str(entry.get("link", "")))):
            continue
        published = entry_date(entry, str(entry.get("link", "")), now)
        if published is None:
            continue
        if (now - published).total_seconds() / 3600.0 > max_age:
            continue
        items.append(
            {
                "title": f"{project['name']}: {title}",
                "url": canonical_url(str(entry.get("link", ""))),
                "summary": clean_html(str(entry.get("summary", "")), limit=400)
                or f"New release of {project['name']}.",
                "ts": iso(published),
                "source_id": project["id"],
                "source_name": f"GitHub · {project['name']}",
                "source_weight": float(project.get("weight", 1.0)),
                "topic": project.get("topic", "news"),
                "kind": "github",
            }
        )
    return items


# --------------------------------------------------------------------------- #
# Scoring and selection
# --------------------------------------------------------------------------- #
def matched_keywords(text: str, topic_cfg: dict[str, Any]) -> list[str]:
    found = [word for word in topic_cfg.get("keywords", []) if matches(text, word)]
    return sorted(set(found), key=str.casefold)


def penalty_factor(text: str, scoring: dict[str, Any]) -> tuple[float, list[str]]:
    factor = 1.0
    hits: list[str] = []
    for rule in scoring.get("penalties", []):
        if not isinstance(rule, dict):
            continue
        for word in rule.get("words", []):
            if matches(text, str(word)):
                factor *= float(rule.get("factor", 1.0))
                hits.append(str(word))
    return factor, sorted(set(hits))


def freshness_at(age_hours: float, half_life_hours: float) -> float:
    """1.0 for a story published now, halving every `half_life_hours`."""
    return math.pow(0.5, age_hours / half_life_hours)


def collection_window(
    edition: dict[str, Any],
    now: datetime,
    last_collected: datetime | None,
    hours_override: float | None = None,
) -> dict[str, Any]:
    """Which stories an edition may use, and whether their age still counts.

    In `since_last` mode the window starts where the last rendered episode's collection
    did, minus `overlap_hours` for items that reach a feed after their date, and never
    exceeds `max_window_hours`. Such a window is *anchored*: it already covers exactly
    the period since the last episode, so every story in it has the same freshness and
    relevance alone decides.

    A window that is not anchored (the first episode, `--hours`, or `fixed` mode) is an
    arbitrary span counted back from now, so newer stories are favoured: freshness halves
    every `half_life_hours`, by default half the window (18 h for 36 h).
    """
    mode = edition.get("window", "since_last")
    capped = False
    anchored = False
    if hours_override:
        hours, reason = float(hours_override), f"--hours {hours_override:g}"
    elif mode == "fixed":
        hours, reason = float(edition["window_hours"]), "fixed window"
    elif last_collected is None:
        hours, reason = float(edition["window_hours"]), "first episode"
    else:
        anchored = True
        overlap = float(edition.get("overlap_hours", DEFAULT_OVERLAP_HOURS))
        since = max(0.0, (now - last_collected).total_seconds() / 3600.0)
        hours = since + overlap
        reason = f"since the last episode, collected {iso(last_collected)}, plus {overlap:g} h overlap"
        limit = float(edition.get("max_window_hours", DEFAULT_MAX_WINDOW_HOURS))
        if hours > limit:
            hours, capped = limit, True
            reason = f"capped at {limit:g} h: the last episode was collected {since / 24:.1f} days ago"
    half_life = None
    if not anchored:
        half_life = edition.get("half_life_hours") or max(hours / 2, 1.0)
    return {
        "start": iso(now - timedelta(hours=hours)),
        "end": iso(now),
        "hours": round(hours, 2),
        "reason": reason,
        "capped": capped,
        "anchored": anchored,
        "half_life_hours": None if half_life is None else round(float(half_life), 2),
    }


def score_item(item: dict[str, Any], show: dict[str, Any], now: datetime) -> dict[str, Any]:
    topic_cfg = show["topics"].get(item["topic"], {})
    topic_weight = float(topic_cfg.get("weight", 0.5))
    scoring = show["scoring"]

    published = datetime.fromisoformat(item["ts"]) if item.get("ts") else None
    if published is None:
        age_hours = None
        # collect drops entries without a reliable date; this only covers items built
        # by hand (tests, custom source maps).
        freshness = DEFAULT_UNDATED_PENALTY
    else:
        age_hours = max(0.0, (now - published).total_seconds() / 3600.0)
        # `collect` sets `decay` from the window: an anchored window does not favour
        # newer stories (see `collection_window`).
        if show["edition"].get("decay", True):
            freshness = freshness_at(
                age_hours, show["edition"].get("half_life_hours") or DEFAULT_HALF_LIFE_HOURS
            )
        else:
            freshness = 1.0

    text = f"{item['title']} {item.get('summary', '')}"
    interests = matched_keywords(text, topic_cfg)
    interest_boost = min(
        1.0 + float(scoring.get("interest_step", 0.3)) * len(interests),
        float(scoring.get("interest_cap", 2.2)),
    )
    impact_hits = [word for word in scoring.get("impact_words", []) if matches(text, word)]
    impact_boost = min(
        1.0 + float(scoring.get("impact_step", 0.25)) * len(set(impact_hits)),
        float(scoring.get("impact_cap", 1.8)),
    )
    penalty, penalty_hits = penalty_factor(text, scoring)
    item["vetoed"] = any(matches(text, word) for word in scoring.get("vetoes", []))
    item["age_hours"] = round(age_hours, 1) if age_hours is not None else None
    item["interests_matched"] = interests
    item["impact_hits"] = sorted(set(impact_hits))
    item["penalty_hits"] = penalty_hits
    item["score"] = round(
        float(item.get("source_weight", 1.0)) * topic_weight * freshness * interest_boost * impact_boost * penalty,
        4,
    )
    return item


def jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def cluster_items(
    items: Iterable[dict[str, Any]],
    show: dict[str, Any],
    threshold: float = CLUSTER_THRESHOLD,
) -> list[dict[str, Any]]:
    scoring = show["scoring"]
    clusters: list[dict[str, Any]] = []
    for item in sorted(items, key=lambda entry: entry["score"], reverse=True):
        item_tokens = tokens(item["title"])
        placed = False
        for cluster in clusters:
            if item["source_id"] == cluster["source_id"]:
                continue
            if jaccard(item_tokens, cluster["title_tokens"]) >= threshold:
                cluster["items"].append(item)
                cluster["sources"].add(item["source_name"])
                cluster["links"].append({"source": item["source_name"], "url": item["url"]})
                placed = True
                break
        if not placed:
            clusters.append(
                {
                    "topic": item["topic"],
                    "title": item["title"],
                    "url": item["url"],
                    "source_id": item["source_id"],
                    "source_name": item["source_name"],
                    "ts": item.get("ts"),
                    "summary": item.get("summary", ""),
                    "score": item["score"],
                    "title_tokens": item_tokens,
                    "items": [item],
                    "sources": {item["source_name"]},
                    "links": [{"source": item["source_name"], "url": item["url"]}],
                }
            )
    for cluster in clusters:
        best = max(cluster["items"], key=lambda entry: entry["score"])
        cluster["title"] = best["title"]
        cluster["url"] = best["url"]
        cluster["summary"] = best.get("summary", "")
        cluster["ts"] = best.get("ts")
        cluster["age_hours"] = best.get("age_hours")
        cluster["source_name"] = best["source_name"]
        cluster["source_id"] = best["source_id"]
        cluster["interests_matched"] = sorted(
            {word for item in cluster["items"] for word in item.get("interests_matched", [])}
        )
        cluster["penalty_hits"] = sorted(
            {word for item in cluster["items"] for word in item.get("penalty_hits", [])}
        )
        cluster["sources"] = sorted(cluster["sources"])
        corroboration = min(
            1.0 + float(scoring.get("corroboration_step", 0.15)) * (len(cluster["sources"]) - 1),
            float(scoring.get("corroboration_cap", 1.45)),
        )
        cluster["corroboration"] = round(corroboration, 3)
        cluster["score"] = round(max(item["score"] for item in cluster["items"]) * corroboration, 4)
        cluster.pop("title_tokens", None)
    return sorted(clusters, key=lambda entry: entry["score"], reverse=True)


def story_family(story: dict[str, Any], families: list[dict[str, Any]]) -> str | None:
    """The first `scoring.families` entry whose words appear in the story, or None."""
    text = f"{story['title']} {story.get('summary', '')}"
    for family in families:
        if not isinstance(family, dict) or not family.get("name"):
            continue
        if any(matches(text, str(word)) for word in family.get("words", [])):
            return str(family["name"])
    return None


def select_stories(
    clusters: list[dict[str, Any]],
    show: dict[str, Any],
    quota_skips: Counter[str] | None = None,
) -> list[dict[str, Any]]:
    """Take the best clusters first, skipping any that would break a limit.

    Four limits apply: `target_stories` in total, `max_per_source` per feed,
    each topic's `quota` and each family's `max`. Topic weight is already part
    of the score, so there is no separate pass per topic. `quota_skips`, when
    given, counts per topic the stories skipped only because the quota was full.
    """
    topics = show["topics"]
    target = int(show["edition"]["target_stories"])
    max_per_source = int(show["edition"]["max_per_source"])
    families = [
        family
        for family in show["scoring"].get("families", [])
        if isinstance(family, dict) and family.get("name")
    ]
    family_limits = {str(family["name"]): int(family.get("max", 1)) for family in families}
    per_source: Counter[str] = Counter()
    per_topic: Counter[str] = Counter()
    per_family: Counter[str] = Counter()
    selected: list[dict[str, Any]] = []
    for cluster in sorted(clusters, key=lambda entry: entry["score"], reverse=True):
        if len(selected) >= target:
            break
        source = str(cluster.get("source_id") or cluster["source_name"])
        topic = cluster["topic"]
        family = story_family(cluster, families)
        if per_source[source] >= max_per_source:
            continue
        if per_topic[topic] >= int(topics.get(topic, {}).get("quota", target)):
            if quota_skips is not None:
                quota_skips[topic] += 1
            continue
        if family is not None and per_family[family] >= family_limits[family]:
            continue
        per_source[source] += 1
        per_topic[topic] += 1
        if family is not None:
            per_family[family] += 1
        cluster["family"] = family
        selected.append(cluster)
    return selected


def quota_hint(selected: list[dict[str, Any]], show: dict[str, Any], quota_skips: Counter[str]) -> str:
    """A note when topic quotas leave the selection short of `target_stories`."""
    target = int(show["edition"]["target_stories"])
    if len(selected) >= target or not quota_skips:
        return ""
    full = ", ".join(
        f"{topic} (quota {show['topics'][topic]['quota']}, {count} more skipped)"
        for topic, count in sorted(quota_skips.items())
    )
    return (
        f"{len(selected)} of {target} stories: topic quota full for {full}. "
        "Raise or remove the quota in show.yaml to fill target_stories."
    )


# --------------------------------------------------------------------------- #
# Memory of covered stories
# --------------------------------------------------------------------------- #
def _figure_key(word: str, after: str, next_word: str) -> str | None:
    """A figure as a value, so `57bn` and `57 billion` are the same; None when too small.

    `after` is the text right after the number, to see a `%`. Plain numbers below 10
    without a unit say little (`3 people`), so they are left out, as in `extract_figures`.
    """
    if after.lstrip("  ").startswith("%"):
        value = _parse_numeric(word, None)
        return None if value is None else f"#{value:g}%"
    match = SCALED_NUMBER_RE.match(word)
    number, unit = (match.group(1), match.group(2)) if match else (word, None)
    if unit is None and next_word.casefold() in SCALE_WORDS:
        unit = SCALE_WORDS[next_word.casefold()]
    value = _parse_numeric(number, unit)
    if value is None or (unit is None and value < 10):
        return None
    return f"#{value:g}"


def salient_tokens(text: str) -> set[str]:
    """Names and figures: the words that tell one story from another on the same topic.

    - A capitalised word in the middle of a sentence (`OpenAI`, `Musk`, `Consejo`).
    - A capitalised word that opens a sentence, when the text never writes it in lower
      case and it opens another sentence or appears mid-sentence too: summaries tend to
      open with their subject (`Nvidia reports...`. `Nvidia posted...`).
    - A word with a digit: an identifier as written (`M5`, `GPT-6`), a number as its
      value (`57bn`, `57 billion`). Bare years and plain numbers below 10 are left out.

    Days, months, generic institutions (COMMON_NAMES) and two-letter capitals (`AI`,
    `US`) name nothing in particular and are left out. A sentence in Title Case only
    gives its figures. Scripts without capitals give figures only.
    """
    found: set[str] = set()
    openers: Counter[str] = Counter()
    lowercase: set[str] = set()
    capitalised: set[str] = set()
    for sentence in SENTENCE_RE.split(text):
        spans = list(SALIENT_WORD_RE.finditer(sentence))
        words = [span.group(0) for span in spans]
        title_case = len(words) >= 4 and sum(word[0].isupper() for word in words) >= 0.6 * len(words)
        for index, word in enumerate(words):
            if any(char.isdigit() for char in word):
                if YEAR_RE.match(word):
                    continue
                if NUMBER_RE.match(word) or SCALED_NUMBER_RE.match(word):
                    following = words[index + 1] if index + 1 < len(words) else ""
                    after = sentence[spans[index].end() : spans[index].end() + 2]
                    key = _figure_key(word, after, following)
                    if key:
                        found.add(key)
                else:
                    found.add(fold(word))
                continue
            name = POSSESSIVE_RE.split(fold(word))[0]
            if not word[0].isupper():
                lowercase.add(name)
                continue
            if title_case or len(name) < 2 or (word.isupper() and len(word) <= 2):
                continue
            if name in STOPWORDS or strip_accents(name) in COMMON_NAMES:
                continue
            if index:
                capitalised.add(name)
            else:
                openers[name] += 1
    found |= {name for name in capitalised if name not in lowercase}
    found |= {
        name
        for name, count in openers.items()
        if name not in lowercase and (count > 1 or name in capitalised) and len(name) > 2
    }
    return found


def _article_tokens(title: str, summary: str) -> tuple[set[str], set[str]]:
    """(headline tokens, names and figures of headline and summary) for `_same_story`.

    A headline with fewer than three significant words (`Hermes: v1.2.3`) gives no
    headline tokens: `tokens` would fall back to character pairs, which make two
    releases of one project look alike.
    """
    words = [word for word in WORD_RE.findall(fold(title)) if len(word) > 2 and word not in STOPWORDS]
    return (tokens(title) if len(words) >= 3 else set()), salient_tokens(f"{title}. {summary}")


def _same_story(
    left: list[tuple[set[str], set[str]]], right: list[tuple[set[str], set[str]]]
) -> bool:
    """True when an article of one story is about the same thing as one of the other.

    Their headlines pass CLUSTER_THRESHOLD, as when clustering, or they share at least
    MEMORY_MIN_SHARED names and figures and those pass MEMORY_THRESHOLD. Comparing all
    the words of the summaries would not do: two stories on one topic share much of
    their vocabulary ("new model", "available today"), but not their names and figures.
    """
    for left_title, left_names in left:
        for right_title, right_names in right:
            if jaccard(left_title, right_title) >= CLUSTER_THRESHOLD:
                return True
            shared = len(left_names & right_names)
            if shared >= MEMORY_MIN_SHARED and jaccard(left_names, right_names) >= MEMORY_THRESHOLD:
                return True
    return False


def covered_urls(history: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Canonical URL → the episodes that cited it, newest first."""
    found: dict[str, list[dict[str, Any]]] = {}
    for episode in history:  # newest first
        for story in episode["stories"]:
            for article in story.get("articles") or []:
                url = canonical_url(str(article.get("url") or ""))
                previous = found.setdefault(url, []) if url else []
                if url and episode["edition"] not in [entry["edition"] for entry in previous]:
                    previous.append({"edition": episode["edition"], "number": episode["number"]})
    return found


def drop_covered(
    items: list[dict[str, Any]], history: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split items into (kept, already covered): an article an episode cited is not news again."""
    urls = covered_urls(history)
    kept: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    for item in items:
        previous = urls.get(item["url"])
        if previous is None:
            kept.append(item)
        else:
            dropped.append({**item, "covered_in": previous})
    return kept, dropped


def apply_memory(
    clusters: list[dict[str, Any]], history: list[dict[str, Any]], show: dict[str, Any]
) -> list[dict[str, Any]]:
    """Mark stories already covered and cool down the ones that keep coming back.

    `history` holds the episodes within `memory_days`, newest first (`recent_coverage`).
    A cluster is the same story as a covered one when their articles read alike (see
    `_same_story`). For each of the last COOLDOWN_EPISODES episodes that carried the
    same story or a story of the same `scoring.families` entry, the score is multiplied
    by `repeat_penalty`: a recurring story or theme has to beat fresh ones to get in.
    """
    if not history:
        return clusters
    penalty = float(show["edition"].get("repeat_penalty", DEFAULT_REPEAT_PENALTY))
    families = show["scoring"].get("families", [])
    covered = [
        (
            episode,
            [
                [
                    _article_tokens(str(article.get("title") or ""), str(article.get("summary") or ""))
                    for article in story.get("articles") or []
                ]
                for story in episode["stories"]
            ],
            {story.get("family") for story in episode["stories"] if story.get("family")},
        )
        for episode in history
    ]
    for cluster in clusters:
        members = cluster.get("items") or [cluster]
        # A release headline is mostly the project name: two releases of one project
        # would read as the same story, so releases are only matched by link.
        articles = (
            []
            if all(item.get("kind") == "github" for item in members)
            else [_article_tokens(item["title"], item.get("summary", "")) for item in members]
        )
        family = story_family(cluster, families)
        previous: list[dict[str, Any]] = []
        reasons: list[str] = []
        repeats = 0
        for index, (episode, stories, episode_families) in enumerate(covered):
            same = any(_same_story(articles, story) for story in stories)
            if same:
                previous.append({"edition": episode["edition"], "number": episode["number"]})
            if index >= COOLDOWN_EPISODES:
                continue
            if same:
                repeats += 1
                reasons.append(f"story in #{episode['number']}")
            elif family is not None and family in episode_families:
                repeats += 1
                reasons.append(f"family {family} in #{episode['number']}")
        if previous:
            cluster["covered_in"] = previous
        if repeats:
            factor = penalty**repeats
            cluster["cooldown"] = {"factor": round(factor, 4), "reasons": reasons}
            cluster["score"] = round(cluster["score"] * factor, 4)
    return sorted(clusters, key=lambda entry: entry["score"], reverse=True)


# --------------------------------------------------------------------------- #
# Dossier
# --------------------------------------------------------------------------- #
def _fmt_age(hours: float | None) -> str:
    if hours is None:
        return "undated"
    if hours < 1:
        return "less than 1 h old"
    if hours < 24:
        return f"{hours:.0f} h old"
    return f"{hours / 24:.1f} days old"


def other_coverage(story: dict[str, Any]) -> list[dict[str, Any]]:
    """The other articles clustered into a story, newest first.

    The story keeps its best-scored headline; the others may carry a later update or
    another angle, so the writer sees them all and decides.
    """
    others = [item for item in story.get("items") or [] if item.get("url") != story.get("url")]
    return sorted(others, key=lambda item: item.get("ts") or "", reverse=True)


def render_brief(
    show: dict[str, Any],
    edition: str,
    selected: list[dict[str, Any]],
    extra: str = "",
    window: dict[str, Any] | None = None,
) -> str:
    host_names = " / ".join(host["name"] for host in show["hosts"])
    minutes = show["show"]["target_words"] / WORDS_PER_MINUTE
    unit = "minute" if round(minutes) == 1 else "minutes"
    lines = [
        f"# {show['show']['title']} · {edition}",
        "",
        f"Write the script in **{show['show']['language']}**. Target: about "
        f"{show['show']['target_words']} words (roughly {minutes:.0f} {unit} at {WORDS_PER_MINUTE} words per minute; "
        f"in Chinese or Japanese, {CJK_CHARS_PER_WORD} characters count as one word).",
        "",
        "This is raw material, not a finished script. The editorial judgement is yours: "
        "drop any story that does not deserve a place, and say less rather than fill.",
        "",
    ]
    if window:
        since = window.get("since")
        period = f"Stories published from {window['start']} to {window['end']} ({window['hours']:g} h"
        period += f", since episode #{since['number']})." if since else f": {window['reason']})."
        if window.get("capped"):
            period += " The window was capped, so older news since the last episode is not here."
        lines += ["## Period covered", "", period, ""]
    if show["show"].get("style"):
        lines += ["## Editorial brief", "", show["show"]["style"], ""]
    lines += ["## Script format", ""]
    example = [
        "```markdown",
        "---",
        f"edition: {edition}",
        "subtitle: A short title, 2-6 words",
        "---",
        "",
        "## 01 · A block title",
        f"{show['hosts'][0]['name'].upper()}: First line.",
    ]
    if len(show["hosts"]) > 1:
        example.append(f"{show['hosts'][-1]['name'].upper()}: Reply.")
    example += ["[Sources: 1, 4]", "```", ""]
    lines += example
    lines += [
        f"- Speaker labels are the host names in capitals: {host_names}.",
        "- End every block with `[Sources: 1, 4]` using the ids below. Use `[Sources: -]` only "
        "for blocks that cite nothing (opening, closing).",
        "- Every number in the script must appear in the summary of a source cited in that block. "
        "If a figure is not there, verify it yourself or leave it out.",
        "- Opinions and asides are welcome when they fit the show. A fact in them (a name, a date, "
        "a figure) must still be true: confirm it, or say it without the detail.",
        "- Do not invent names, quotes, dates or figures. Do not turn the episode into ad copy.",
        "- When a name, quote or date is written differently in the source because you translated it, "
        "add the original, copied from the source, before the sources line: "
        "`[Translated: as you say it = as the source writes it; ...]`. It is not read aloud.",
        "",
        "## Stories available",
        "",
        "| id | topic | age | headline | source |",
        "|----|-------|-----|----------|--------|",
    ]
    for index, story in enumerate(selected, 1):
        title = str(story["title"]).replace("|", "·")
        if story.get("covered_in"):
            title += f" (covered in #{story['covered_in'][0]['number']})"
        lines.append(
            f"| {index} | {story['topic']} | {_fmt_age(story.get('age_hours'))} | {title} | "
            f"{story['source_name']} |"
        )
    lines.append("")
    for index, story in enumerate(selected, 1):
        lines += [
            f"### [{index}] {story['title']}",
            "",
            f"- Source: {story['source_name']} ({story.get('ts') or 'undated'})",
            f"- Link: {story['url']}",
        ]
        if story.get("interests_matched"):
            lines.append(f"- Keywords: {', '.join(story['interests_matched'])}")
        if story.get("covered_in"):
            last = story["covered_in"][0]
            lines.append(
                f"- Already covered in episode #{last['number']} ({last['edition']}): "
                "tell only what is new since then, briefly, or drop it if nothing is."
            )
        lines += ["", story.get("summary") or "(no summary in the feed; open the link if it matters)", ""]
        others = other_coverage(story)
        if others:
            newest = max(story.get("items") or [story], key=lambda entry: entry.get("ts") or "")
            lines.append("Other coverage of this story, newest first:")
            lines.append("")
            for article in others:
                lines.append(
                    f"- {article['source_name']} ({article.get('ts') or 'undated'}): "
                    f"{article['title']} · {article['url']}"
                )
                if article.get("summary"):
                    lines.append(f"  {article['summary']}")
            if newest.get("url") != story.get("url"):
                lines += [
                    "",
                    f"The newest article is from {newest['source_name']}: check it for the latest "
                    "state of the story, but confirm it is about the same thing before using it.",
                ]
            lines.append("")
    if extra.strip():
        lines += ["## Additional context", "", extra.strip(), ""]
    return "\n".join(lines).rstrip() + "\n"


# --------------------------------------------------------------------------- #
# Script format and checks
# --------------------------------------------------------------------------- #
class ScriptError(ValueError):
    """The script cannot be parsed at all."""


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        meta = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError as exc:
        raise ScriptError(f"frontmatter is not valid YAML: {exc}") from exc
    if not isinstance(meta, dict):
        raise ScriptError("frontmatter must be a mapping")
    return meta, parts[2]


SOURCE_REF_RE = re.compile(r"#?(?P<start>\d+)(?:\s*[-‐-―]\s*#?(?P<end>\d+))?|(?P<bad>[^\s,;]+)")


def parse_source_ids(body: str) -> tuple[list[int], list[str]]:
    """Source ids from the inside of a `[Sources: ...]` line, and the parts that are not ids.

    Ids are separated by commas, semicolons or spaces. A range such as `1-4` (hyphen
    or dash) expands to every id in it. Anything else is returned as unreadable.
    """
    ids: list[int] = []
    bad: list[str] = []
    for match in SOURCE_REF_RE.finditer(body):
        if match.group("bad"):
            bad.append(match.group("bad"))
            continue
        start = int(match.group("start"))
        end = int(match.group("end") or start)
        if end < start:
            bad.append(match.group(0))
            continue
        ids.extend(range(start, end + 1))
    return ids, bad


def parse_translations(body: str) -> tuple[list[tuple[str, str]], list[str]]:
    """(as said, as the source writes it) pairs of a `[Translated: ...]` line, and the unreadable parts.

    Pairs are separated by semicolons; one inside quotation marks belongs to the quote.
    """
    # Same length, so the positions are those of `body`.
    masked = QUOTE_RE.sub(lambda match: "x" * len(match.group(0)), body)
    pairs: list[tuple[str, str]] = []
    bad: list[str] = []
    for match in re.finditer(r"[^;；]+", masked):
        part = body[match.start() : match.end()].strip()
        said, separator, original = (
            piece.strip() for piece in (part.partition("=") if part else ("", "", ""))
        )
        if separator and _plain_words(said) and _plain_words(original):
            pairs.append((said, original))
        elif part:
            bad.append(part)
    return pairs, bad


def parse_script(text: str, hosts: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    meta, body = split_frontmatter(text)
    speakers = {unicodedata.normalize("NFC", host["name"]).casefold(): host["name"] for host in hosts}
    sources_re = re.compile(r"^\[Sources:\s*(?P<body>.*?)\]\s*$", re.I)
    translated_re = re.compile(r"^\[Translated:\s*(?P<body>.*?)\]\s*$", re.I)
    blocks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("###"):
            current = None
            continue
        if line.startswith("## "):
            current = {
                "title": line[3:].strip(),
                "lines": [],
                "sources": [],
                "translated": [],
                "no_sources": False,
                "raw": [],
            }
            blocks.append(current)
            continue
        if current is None:
            continue
        if line.startswith("#") or line.startswith(">"):
            continue
        sources_match = sources_re.match(line)
        if sources_match:
            body_text = sources_match.group("body").strip()
            if body_text in {"-", "–", "—", ""}:
                current["no_sources"] = True
            else:
                ids, bad = parse_source_ids(body_text)
                # A second `[Sources: ...]` line in the same block adds to the first.
                current["sources"] += [number for number in ids if number not in current["sources"]]
                current.setdefault("bad_sources", []).extend(bad)
            continue
        translated_match = translated_re.match(line)
        if translated_match:
            pairs, bad = parse_translations(translated_match.group("body"))
            current["translated"] += pairs
            current.setdefault("bad_translated", []).extend(bad)
            continue
        current["raw"].append(line)
        label, separator, speech = line.partition(":")
        if not separator or not speech:
            continue
        label = unicodedata.normalize("NFC", label)
        canonical = speakers.get(label.casefold())
        if canonical is not None:
            current["lines"].append({"speaker": canonical, "text": speech.strip()})
        elif speech[0].isspace() and _speaker_token(label):
            current.setdefault("unknown", []).append(label)
    return meta, blocks


def check_edition(value: str) -> str:
    """Return the edition label, or fail if it could escape the show directory."""
    edition = str(value).strip()
    if not EDITION_RE.match(edition):
        raise ConfigError(
            f"edition {edition!r} is not valid: use YYYY-MM-DD, or letters, digits, "
            "`-` and `_` (no slashes or dots)"
        )
    return edition


def script_edition(meta: dict[str, Any], script_path: Path, data_dir: Path) -> str | None:
    """The edition a script belongs to: frontmatter first, then its folder.

    A frontmatter `edition` is checked for format only (see `check_edition`);
    whether data/<edition>/ exists is left to the caller. Without one, the
    script's folder is used if it is an edition in data/. Otherwise None.
    """
    edition = str(meta.get("edition") or "").strip()
    if edition:
        return check_edition(edition)
    folder = script_path.resolve().parent
    if folder.parent == data_dir.resolve() and (folder / "selected.json").exists():
        return folder.name
    return None


def load_source_map(edition_dir: Path) -> dict[int, dict[str, Any]]:
    path = edition_dir / "selected.json"
    if not path.exists():
        raise ConfigError(f"missing {path}; run `collect` first")
    payload = json.loads(path.read_text(encoding="utf-8"))
    selected = payload.get("selected", payload if isinstance(payload, list) else [])
    return {index: story for index, story in enumerate(selected, 1)}


def _unit_key(unit: str | None) -> str:
    """`%`, a scale word (`thousand`, `million`, `billion`, `k`, `m`, `bn`) or `""`."""
    key = SPACE_RE.sub("", unit or "").casefold()  # "per cent" -> "percent"
    return "%" if key in {"%", "percent"} else key


def _parse_numeric(token: str, unit: str | None) -> float | None:
    raw = token.replace("\u00a0", " ").replace("\u202f", " ").strip()
    raw = raw.replace("'", " ").replace(" ", "")
    multiplier = 1.0
    unit_key = _unit_key(unit)
    if unit_key == "%":
        multiplier = 1.0
    elif unit_key in {"thousand", "k"}:
        multiplier = 1_000.0
    elif unit_key in {"million", "m"}:
        multiplier = 1_000_000.0
    elif unit_key in {"billion", "bn"}:
        multiplier = 1_000_000_000.0
    has_dot = "." in raw
    has_comma = "," in raw
    try:
        if has_dot and has_comma:
            decimal = "." if raw.rfind(".") > raw.rfind(",") else ","
            thousands = "," if decimal == "." else "."
            value = float(raw.replace(thousands, "").replace(decimal, "."))
        elif has_comma or has_dot:
            # One kind of separator: several of them, or one followed by exactly three
            # digits, group thousands (1,500,000 / 1.500.000 / 12,345); otherwise it
            # is the decimal mark (1,5 / 1.5).
            separator = "," if has_comma else "."
            parts = raw.split(separator)
            groups = len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3)
            if groups and parts[0] and all(len(part) == 3 for part in parts[1:]):
                value = float("".join(parts))
            else:
                value = float(raw.replace(separator, "."))
        else:
            value = float(raw)
    except ValueError:
        return None
    return value * multiplier


def extract_figures(text: str) -> list[tuple[str, str | None]]:
    figures: list[tuple[str, str | None]] = []
    for match in FIGURE_RE.finditer(text):
        token = match.group("num")
        unit = match.group("unit")
        digits = re.sub(r"\D", "", token)
        if not unit and len(digits) == 4 and 1900 <= int(digits) <= 2100 and not re.search(r"[.,\s']", token):
            continue
        if len(digits) < 2 and not unit:
            continue
        figures.append((token, unit))
    return figures


def _figure(token: str, unit: str | None) -> tuple[str, float, float] | None:
    """(kind, value, number as written) for one figure.

    kind is `percent`, `scaled` (thousand/million/billion, k/m/bn) or `plain`.
    For `3.8 million` the value is 3,800,000 and the number as written is 3.8.
    """
    written = _parse_numeric(token, None)
    if written is None:
        return None
    key = _unit_key(unit)
    if key == "%":
        return "percent", written, written
    if key:
        value = _parse_numeric(token, unit)
        return ("scaled", value, written) if value is not None else None
    return "plain", written, written


def _same(left: float, right: float) -> bool:
    return math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-9)


def figure_supported(token: str, unit: str | None, corpus: str) -> bool:
    """True when a figure in the corpus states the same quantity.

    Every number in the corpus is parsed the same way as the script's, so values are
    compared, not strings: `1,500,000` and `1.5 million` are the same figure, and `10`
    is not found in "2010" or "10.5".

    - A percentage needs a percentage: `10%` is not supported by "10 billion".
    - A scaled figure needs the same value: `3.8 million` matches "3,800,000" or "3.8m".
    - A plain number matches the same value, or a number written the same way with a
      unit, because the script may say the unit in words the check does not know
      ("10 por ciento", "5 millones").
    """
    claim = _figure(token, unit)
    if claim is None:
        return False
    kind, value, written = claim
    for match in FIGURE_RE.finditer(corpus):
        found = _figure(match.group("num"), match.group("unit"))
        if found is None:
            continue
        found_kind, found_value, found_written = found
        if kind == "percent":
            if found_kind == "percent" and _same(found_value, value):
                return True
        elif kind == "scaled":
            if found_kind != "percent" and _same(found_value, value):
                return True
        elif (found_kind != "percent" and _same(found_value, value)) or _same(found_written, value):
            return True
    return False


# Quotes, names and dates. Like the figure check, these compare the script with the
# cited text and only warn: a true claim may be missing from a short summary, so a
# warning means "verify this", not "this is false". What the script translates is checked
# through its original, given in a `[Translated: ...]` line.
QUOTE_RE = re.compile(
    r"""(?<!\d)"(?=\S)([^"]+)(?<=\S)"|“([^“”]+)”|„([^„“”]+)[“”]|«([^«»]+)»|「([^「」]+)」"""
)
ELLIPSIS_RE = re.compile(r"[\[(]?(?:\.{3}|…)[\])]?")
# A word, with the numbered parts of an identifier kept together (`GPT-5.2`, `F-35`).
NAME_RE = re.compile(r"[^\W_]+(?:[-.][^\W_]*\d[^\W_]*)*")
INNER_CAPITAL_RE = re.compile(r"[^\W\d_]*[a-zß-öø-ÿ][A-ZÀ-ÖØ-Þ]")
HONORIFIC_RE = re.compile(r"\b(?:mr|mrs|ms|dr|dra|sr|sra|st|prof)\.$", re.I)
# Capitals that are vocabulary, or a country the source calls `US`, not names to verify.
# Two-letter ones (`AI`, `EU`) are always skipped. These lists only take out the most
# common false alarms; they are not meant to be complete, because the agent dismisses the
# rest at a glance. Leave out words that are also a name in the news (`SMIC`, `Reyes`).
COMMON_CAPITALS = {
    "ceo", "cfo", "cto", "coo", "phd", "vip", "api", "cpu", "gpu", "ram", "ssd", "usb", "pdf",
    "gif", "sms", "pin", "faq", "diy", "gps", "led", "llm", "ok", "tv", "pc", "dj",
    "dna", "rna", "hiv", "ufo", "halloween", "united", "states",
}
# Only the list of the show language is used: `Noël` is Christmas in French and a person
# elsewhere. German needs none, since its plain capitals are not checked.
LANGUAGE_CAPITALS = {
    "en": {"christmas", "xmas", "easter", "thanksgiving", "god", "bible", "aids", "gdp", "ngo", "vat", "atm"},
    "es": {
        "navidad", "nochebuena", "nochevieja", "pascua", "dios", "biblia", "unidos",
        "adn", "arn", "pib", "ong", "dni", "nif", "iva", "irpf", "itv", "sida", "vih", "ovni",
    },
    "fr": {"noel", "paques", "dieu", "bible", "adn", "arn", "pib", "ong", "tva", "sida", "vih", "ovni"},
    "it": {
        "natale", "capodanno", "pasqua", "ferragosto", "dio", "bibbia", "uniti",
        "pil", "ong", "iva", "aids",
    },
    "pt": {
        "natal", "reveillon", "pascoa", "carnaval", "deus", "biblia", "unidos",
        "pib", "ong", "iva", "cpf", "cnpj", "aids", "sida", "vih", "ovni",
    },
}

LANGUAGE_NAMES = {
    "en": {"en", "eng", "english", "ingles"},
    "es": {"es", "spa", "spanish", "espanol", "castellano"},
    "fr": {"fr", "fra", "fre", "french", "francais", "frances"},
    "de": {"de", "deu", "ger", "german", "deutsch", "aleman"},
    "it": {"it", "ita", "italian", "italiano"},
    "pt": {"pt", "por", "portuguese", "portugues"},
}
# Without accents, January and Monday first.
MONTHS = {
    "en": "january february march april may june july august september october november december",
    "es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
    "fr": "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre",
    "de": "januar februar marz april mai juni juli august september oktober november dezember",
    "it": "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre",
    "pt": "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro",
}
WEEKDAYS = {
    "en": "monday tuesday wednesday thursday friday saturday sunday",
    "es": "lunes martes miercoles jueves viernes sabado domingo",
    "fr": "lundi mardi mercredi jeudi vendredi samedi dimanche",
    "de": "montag dienstag mittwoch donnerstag freitag samstag sonntag",
    "it": "lunedi martedi mercoledi giovedi venerdi sabato domenica",
    "pt": "segunda-feira terca-feira quarta-feira quinta-feira sexta-feira sabado domingo",
}
# Only read next to a day number (`Nov. 25`): on their own they are other words.
MONTH_ABBREVIATIONS = {
    "en": "jan feb mar apr - jun jul aug sep oct nov dec",
    "es": "ene feb mar abr - jun jul ago sep oct nov dic",
}
MONTH_NUMBERS = {
    language: {name: number for number, name in enumerate(names.split(), 1)}
    for language, names in MONTHS.items()
}
MONTH_NUMBERS["es"]["setiembre"] = 9
SHORT_MONTH_NUMBERS = {
    language: {name: number for number, name in enumerate(names.split(), 1) if name != "-"} | {"sept": 9}
    for language, names in MONTH_ABBREVIATIONS.items()
}
WEEKDAY_NUMBERS = {
    language: {name: number for number, name in enumerate(names.split())}
    for language, names in WEEKDAYS.items()
}
WEEKDAY_NUMBERS["de"]["sonnabend"] = 5
CAPITALISED_DATES = {"en", "de"}  # the others write months and weekdays in lower case

NUMERIC_DATE_RE = re.compile(
    r"(?<![\w./-])(?:(?P<year>\d{4})-(?P<month>\d\d)-(?P<day>\d\d)"
    r"|(?P<first>\d{1,2})[/.](?P<second>\d{1,2})[/.](?P<last>(?:19|20)\d\d))(?!\d)"
)


def _date_patterns(language: str) -> tuple[list[re.Pattern[str]], re.Pattern[str]]:
    """(day and month together, a month or weekday on its own) for one language."""
    full = "|".join(sorted(MONTH_NUMBERS[language], key=len, reverse=True))
    short = "|".join(sorted(SHORT_MONTH_NUMBERS.get(language, {}), key=len, reverse=True))
    month = rf"(?P<month>{full}{'|' + short if short else ''})\b"
    year = r"(?:\.?,?\s+(?:del?\s+)?(?P<year>(?:19|20)\d\d)\b)?"
    together = [
        rf"(?<![\w.,:/])(?P<day>\d{{1,2}})(?:st|nd|rd|th|er|º|°|\.)?\s+(?:of\s+|de\s+)?{month}{year}"
    ]
    if language == "en":
        together.append(
            rf"\b{month}\.?\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b"
            rf"(?![.,:]\d|\s?%|\s+(?:percent|per\s?cent|thousand|million|billion)\b){year}"
        )
    alone = "|".join([full, *WEEKDAY_NUMBERS[language]])
    return [re.compile(pattern, re.I) for pattern in together], re.compile(rf"\b(?:{alone})\b", re.I)


DATE_PATTERNS = {language: _date_patterns(language) for language in MONTHS}


def show_language(value: str) -> str:
    """The two-letter code behind `show.language` (`en-GB`, `German`), or "" if not listed."""
    for word in WORD_RE.findall(strip_accents(fold(value))):
        for code, names in LANGUAGE_NAMES.items():
            if word in names:
                return code
    return ""


def _opens_sentence(before: str) -> bool:
    """True when a word after `before` is capitalised by position, whatever it is."""
    if before.endswith(("¿", "¡")):
        return True
    rest = before.rstrip(" \t\u00a0\"'“”„«»‘’([{「")
    if not rest.strip(" -–—"):
        return True
    return rest[-1] in ".!?…:。！？：" and not HONORIFIC_RE.search(rest)


def _quote_spans(text: str) -> list[tuple[int, int, str]]:
    return [
        (match.start(), match.end(), next(group for group in match.groups() if group is not None).strip(" \t\u00a0,"))
        for match in QUOTE_RE.finditer(text)
    ]


def _plain_words(text: str) -> list[str]:
    return WORD_RE.findall(strip_accents(fold(text)))


def quote_supported(quote: str, corpus: str) -> bool:
    """True when the cited text has the same words in the same order.

    Case, accents and punctuation do not count, and a quote cut with an ellipsis needs
    each of its parts. Chinese and Japanese are compared without spaces.
    """
    glue = "" if CJK_CHAR_RE.search(quote) else " "
    if glue:
        corpus = CJK_CHAR_RE.sub(" ", corpus)  # a Latin name inside Japanese text
    haystack = glue + glue.join(_plain_words(corpus)) + glue
    parts = (_plain_words(part) for part in ELLIPSIS_RE.split(quote))
    return all(glue + glue.join(words) + glue in haystack for words in parts if words)


def _name_words(name: str) -> set[str]:
    """The words of an accepted name, as `unsupported_names` compares them."""
    return {strip_accents(fold(word)) for word in NAME_RE.findall(name)} | set(_plain_words(name))


def _number_forms(word: str) -> set[str]:
    """A name with and without a final `s`: `iPhone`/`iPhones`, `Merkel`/`Merkels`."""
    return {word, word + "s", word[:-1]} if word.endswith("s") else {word, word + "s"}


def unsupported_names(text: str, corpus: str, language: str, ignored: set[str]) -> list[str]:
    """Names in one spoken line that the cited text does not have, as written.

    A name is a capitalised word that does not open a sentence, or a word that is a name
    wherever it stands: a capital inside (`OpenAI`, `iPhone`) or a numbered identifier
    (`GPT-6`). German capitalises every noun, so there only the second kind counts.
    Quoted text is left to the quote check. Consecutive missing words are one name.
    """
    text = unicodedata.normalize("NFC", text)
    # Chinese and Japanese put no space around a Latin name; a blank per character does,
    # and keeps the positions.
    spaced = CJK_CHAR_RE.sub(" ", text)
    corpus_words = _plain_words(CJK_CHAR_RE.sub(" ", corpus))
    known = set(corpus_words) | ignored
    phrases = f" {' '.join(corpus_words)} "
    quotes = _quote_spans(text)
    found: list[tuple[int, int]] = []
    for match in NAME_RE.finditer(spaced):
        word, start, end = match.group(0), match.start(), match.end()
        if any(left <= start < right for left, right, _ in quotes):
            continue
        plain = strip_accents(fold(word))
        if any(char.isdigit() for char in word):
            # `4K` and `57bn` start with a digit: those are figures.
            if word[0].isdigit() or not any(char.isupper() for char in word) or plain in ignored:
                continue
            parts = _plain_words(word)
            if f" {' '.join(parts)} " in phrases or "".join(parts) in known:
                continue
        else:
            if len(word) < 2 or (len(word) == 2 and word.isupper()):
                continue
            if not INNER_CAPITAL_RE.match(word) and (
                not word[0].isupper() or language == "de" or _opens_sentence(text[:start])
            ):
                continue
            if _number_forms(plain) & known:
                continue
        if found and re.fullmatch(r"[\s'’-]|\s\w['’]", text[found[-1][1] : start]):
            found[-1] = (found[-1][0], end)
        else:
            found.append((start, end))
    return [text[start:end] for start, end in found]


def _is_date_word(word: str, language: str, opens: bool, spoken: bool) -> bool:
    """Whether a month or weekday name is used as one, going by its case."""
    if language in CAPITALISED_DATES:
        # "May I...", "March on": only a capital by position.
        return word[0].isupper() and not (spoken and opens and word.casefold() in {"may", "march"})
    # `Plácido Domingo` is not a Sunday. A headline may capitalise anything.
    return not spoken or opens or word[0].islower()


def find_dates(
    text: str, languages: Iterable[str], spoken: bool = True
) -> list[tuple[int, int, str, set[tuple[int, int, int]]]]:
    """Dates as (start, end, kind, readings), in the order they appear.

    kind is `date` (readings are (year or 0, month, day)), `month` ((0, month, 0)) or
    `weekday` ((0, 0, weekday), Monday is 0). `03/04/2026` has two readings. `spoken`
    is False for the cited text, where a doubtful word is taken as a date.
    """
    # One character per character, so that positions in `text` stay valid.
    plain = "".join(unicodedata.normalize("NFD", char)[0] for char in text)
    found: list[tuple[int, int, str, set[tuple[int, int, int]]]] = []

    def free(match: re.Match[str]) -> bool:
        return all(match.end() <= start or match.start() >= end for start, end, _, _ in found)

    def add(match: re.Match[str], readings: set[tuple[int, int, int]]) -> None:
        valid = {(y, m, d) for y, m, d in readings if 1 <= m <= 12 and 1 <= d <= 31}
        if valid and free(match):
            found.append((match.start(), match.end(), "date", valid))

    for match in NUMERIC_DATE_RE.finditer(plain):
        if match.group("year"):
            add(match, {(int(match.group("year")), int(match.group("month")), int(match.group("day")))})
        else:
            first, second, year = (int(match.group(key)) for key in ("first", "second", "last"))
            add(match, {(year, second, first), (year, first, second)})
    for language in languages:
        together, alone = DATE_PATTERNS[language]
        months = MONTH_NUMBERS[language]
        for pattern in together:
            for match in pattern.finditer(plain):
                name = match.group("month")
                if language in CAPITALISED_DATES and not name[0].isupper():
                    continue
                month = months.get(name.casefold()) or SHORT_MONTH_NUMBERS[language][name.casefold()]
                add(match, {(int(match.group("year") or 0), month, int(match.group("day")))})
        for match in alone.finditer(plain):
            name = match.group(0)
            if not free(match) or not _is_date_word(
                name, language, _opens_sentence(plain[: match.start()]), spoken
            ):
                continue
            month = months.get(name.casefold())
            if month:
                found.append((match.start(), match.end(), "month", {(0, month, 0)}))
            else:
                weekday = WEEKDAY_NUMBERS[language][name.casefold()]
                found.append((match.start(), match.end(), "weekday", {(0, 0, weekday)}))
    return sorted(found, key=lambda entry: entry[:2])


def known_dates(corpus: str, days: Iterable[date]) -> dict[str, set[tuple[int, int, int]]]:
    """What the cited text says in any listed language, plus `days` in full."""
    known: dict[str, set[tuple[int, int, int]]] = {"date": set(), "month": set(), "weekday": set()}
    for _, _, kind, readings in find_dates(corpus, MONTHS, spoken=False):
        known[kind] |= readings
    for day in days:
        known["date"].add((day.year, day.month, day.day))
        known["weekday"].add((0, 0, day.weekday()))
    known["month"] |= {(0, month, 0) for _, month, _ in known["date"]}
    return known


def date_supported(
    kind: str, readings: set[tuple[int, int, int]], known: dict[str, set[tuple[int, int, int]]]
) -> bool:
    """True when the date is known. A year only counts when both sides give one."""
    if kind != "date":
        return bool(readings & known[kind])
    return any(
        (month, day) == (known_month, known_day) and (not year or not known_year or year == known_year)
        for year, month, day in readings
        for known_year, known_month, known_day in known["date"]
    )


def _calendar_day(value: Any) -> date | None:
    """The day an edition label or an ISO timestamp starts with, if any."""
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _story_text(stories: Iterable[dict[str, Any]]) -> str:
    """Headlines, summaries and feed names of every article clustered into the stories."""
    text = " ".join(
        f"{story.get('title', '')} {story.get('summary', '')} "
        + " ".join(str(extra) for extra in story.get("sources", []))
        + " "
        + " ".join(f"{item.get('title', '')} {item.get('summary', '')}" for item in other_coverage(story))
        for story in stories
    )
    return unicodedata.normalize("NFC", text)


def validate_script(
    text: str,
    show: dict[str, Any],
    sources: dict[int, dict[str, Any]],
    strict: bool = False,
    edition: str | None = None,
) -> dict[str, Any]:
    """Errors and warnings for a script.

    `edition` is the one the caller resolved, for a script without it in the frontmatter:
    its date is always a valid one to say.
    """
    meta, blocks = parse_script(text, show["hosts"])
    errors: list[str] = []
    warnings: list[str] = []
    used: set[int] = set()
    speakers_seen: set[str] = set()
    words = 0
    check_runs = len(show["hosts"]) > 1
    language = show_language(show["show"]["language"])
    languages = [language] if language else []
    edition_day = _calendar_day(meta.get("edition") or edition)
    spoken = " ".join(line["text"] for block in blocks for line in block["lines"])
    own_names = [show["show"]["title"], *(host["name"] for host in show["hosts"])]
    ignored = STOPWORDS | COMMON_NAMES | COMMON_CAPITALS | LANGUAGE_CAPITALS.get(language, set())
    ignored |= {word for name in own_names for word in _plain_words(name)}
    # Sections, guests and nicknames come from how the user describes the show.
    described = " ".join([show["show"]["style"], *(host["brief"] for host in show["hosts"])])
    ignored |= {
        plain
        for word in NAME_RE.findall(unicodedata.normalize("NFC", described))
        if any(char.isupper() for char in word)
        for plain in _name_words(word)
    }
    # A word the script also writes in lower case is vocabulary ("the Internet").
    ignored |= {strip_accents(fold(word)) for word in WORD_RE.findall(spoken) if word.islower()}
    every_cited = sorted({number for block in blocks for number in block["sources"] if number in sources})
    if not blocks:
        errors.append("the script has no blocks: each one starts with `## 01 · Title`")
    for index, block in enumerate(blocks, 1):
        label = block["title"] or f"block {index}"
        if not block["lines"]:
            errors.append(f"block {index} ({label}): no speaker lines")
        if not block["sources"] and not block["no_sources"]:
            errors.append(
                f"block {index} ({label}): missing the `[Sources: ...]` line "
                "(use `[Sources: -]` if it cites nothing)"
            )
        if block.get("bad_sources"):
            errors.append(
                f"block {index} ({label}): unreadable source reference(s) "
                + ", ".join(f"`{part}`" for part in block["bad_sources"])
                + "; use ids such as `[Sources: 1, 4]` or a range such as `[Sources: 2-4]`"
            )
        if block.get("unknown"):
            errors.append(
                f"block {index} ({label}): unknown speaker label(s): "
                + ", ".join(sorted(set(block["unknown"])))
            )
        last_speaker: str | None = None
        run_length = 0
        for line in block["lines"]:
            words += count_words(line["text"])
            speakers_seen.add(line["speaker"])
            run_length = run_length + 1 if line["speaker"] == last_speaker else 1
            last_speaker = line["speaker"]
            if check_runs and run_length == 3:
                warnings.append(
                    f"block {index} ({label}): three or more lines in a row by "
                    f"{line['speaker']}; it reads like a monologue"
                )
        for source_id in block["sources"]:
            if source_id not in sources:
                errors.append(f"block {index} ({label}): source [{source_id}] does not exist")
            else:
                used.add(source_id)
        # Every article clustered into a cited story counts: the brief shows them all.
        cited = [sources[source_id] for source_id in block["sources"] if source_id in sources]
        corpus = _story_text(cited)
        # An opening or a closing cites nothing but names what the episode covers.
        context = cited or [sources[number] for number in every_cited]
        context_text = _story_text(context) if context is not cited else corpus
        # The brief gives the date of every article, so "on Tuesday" can come from there.
        days = [_calendar_day(item.get("ts")) for story in context for item in (story, *other_coverage(story))]
        # A translation is accepted as said. When its original is not in the cited text,
        # that is the one warning to give.
        translations = [said for said, _ in block["translated"]]
        accepted = ignored.union(*(_name_words(said) for said in translations))
        dates = known_dates(
            " . ".join([context_text, *translations]), [day for day in (edition_day, *days) if day]
        )
        for part in block.get("bad_translated", []):
            warnings.append(
                f"block {index} ({label}): unreadable translation `{part}`; "
                "use `[Translated: as said = as in the source; ...]`"
            )
        for said, original in block["translated"]:
            if not quote_supported(original, context_text):
                warnings.append(
                    f"block {index} ({label}): original `{original}` of the translation `{said}` "
                    "is not in the cited summaries"
                )
        figures: list[str] = []
        quotes: list[str] = []
        names: list[str] = []
        unknown_dates: list[str] = []
        for line in block["lines"]:
            spoken_line = unicodedata.normalize("NFC", line["text"])
            quoted = _quote_spans(spoken_line)
            quotes += [
                quote
                for _, _, quote in quoted
                if not any(quote_supported(quote, known) for known in (context_text, *translations))
            ]
            names += unsupported_names(spoken_line, context_text, language, accepted)
            undated = spoken_line
            for start, end, kind, readings in find_dates(spoken_line, languages):
                # The day of a date is not a figure.
                undated = undated[:start] + " " * (end - start) + undated[end:]
                in_quote = any(left <= start < right for left, right, _ in quoted)
                if not in_quote and not date_supported(kind, readings, dates):
                    unknown_dates.append(spoken_line[start:end])
            figures.append(undated)
        for token, unit in extract_figures(" ".join(figures)):
            if not figure_supported(token, unit, corpus):
                warnings.append(
                    f"block {index} ({label}): figure `{token}{unit or ''}` is not in the cited summaries"
                )
        for kind, claims in (("quote", quotes), ("name", names), ("date", unknown_dates)):
            for claim in dict.fromkeys(claims):
                if kind == "name" and any(f" {claim} " in f" {other} " for other in claims if other != claim):
                    continue  # `Altman`, when `Sam Altman` is already listed
                shown = claim if len(claim) <= 80 else claim[:79].rstrip() + "…"
                warnings.append(f"block {index} ({label}): {kind} `{shown}` is not in the cited summaries")
    for host in show["hosts"]:
        if host["name"] not in speakers_seen:
            errors.append(f"the script has no line for {host['name']}")
    target_words = int(show["show"]["target_words"])
    if target_words and words < target_words * 0.6:
        warnings.append(f"{words} words is well below the target of {target_words}")
    if target_words and words > target_words * 1.5:
        warnings.append(f"{words} words is well above the target of {target_words}")
    subtitle = str(meta.get("subtitle") or "").strip()
    if not subtitle:
        warnings.append("frontmatter has no `subtitle`; the episode will be titled with its number only")
    elif len(subtitle) > 60:
        warnings.append(f"subtitle is {len(subtitle)} characters; keep it short for chat apps")
    edition = str(meta.get("edition") or "").strip()
    if not edition:
        warnings.append("frontmatter has no `edition`; the file name will be used")
    return {
        "meta": meta,
        "blocks": blocks,
        "errors": errors,
        "warnings": warnings,
        "words": words,
        "minutes": round(words / WORDS_PER_MINUTE, 1),
        "used": sorted(used),
        "unused": sorted(set(sources) - used),
        "speakers": sorted(speakers_seen),
        "ok": not errors and (not strict or not warnings),
    }


# --------------------------------------------------------------------------- #
# State
# --------------------------------------------------------------------------- #
# state/editions.json maps each rendered edition to a record:
#   {"number": 12, "collected_at": "<ISO>", "rendered_at": "<ISO>"}
# Shows rendered with version 0.2 stored only the number (`"2026-11-25": 12`); those
# entries are still read, and `last_collection` takes their collection time from the
# edition's selected.json.
def load_episodes(home: Path) -> dict[str, dict[str, Any]]:
    path = home / STATE_DIR / "editions.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    episodes: dict[str, dict[str, Any]] = {}
    for key, value in data.items():
        record = dict(value) if isinstance(value, dict) else {"number": value}
        record["number"] = int(record["number"])
        episodes[str(key)] = record
    return episodes


def _write_episodes(home: Path, episodes: dict[str, dict[str, Any]]) -> None:
    path = home / STATE_DIR / "editions.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(dict(sorted(episodes.items())), indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def load_ledger(home: Path) -> dict[str, int]:
    """Edition → episode number."""
    return {edition: record["number"] for edition, record in load_episodes(home).items()}


def save_ledger(home: Path, ledger: dict[str, int]) -> None:
    """Set episode numbers, keeping the rest of each record."""
    episodes = load_episodes(home)
    for edition, number in ledger.items():
        episodes.setdefault(edition, {})["number"] = int(number)
    _write_episodes(home, episodes)


def record_episode(home: Path, edition: str, number: int, collected_at: str | None) -> None:
    """Called by `render`: the number, when its stories were collected and when it was rendered."""
    episodes = load_episodes(home)
    episodes[edition] = {
        "number": int(number),
        "collected_at": collected_at,
        "rendered_at": iso(datetime.now(timezone.utc)),
    }
    _write_episodes(home, episodes)


def collected_at(edition_dir: Path) -> str | None:
    """`generated_at` from an edition's selected.json, if it has one."""
    try:
        payload = json.loads((edition_dir / "selected.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload.get("generated_at") if isinstance(payload, dict) else None


def last_collection(home: Path, exclude: str | None = None) -> tuple[str, int, datetime] | None:
    """(edition, number, collection time) of the most recently collected rendered episode.

    Only rendered episodes count, so a test `collect` does not move the next window.
    `exclude` leaves out the edition being collected again.
    """
    best: tuple[str, int, datetime] | None = None
    for edition, record in load_episodes(home).items():
        if edition == exclude:
            continue
        stamp = record.get("collected_at") or collected_at(home / DATA_DIR / edition)
        if not stamp:
            continue
        try:
            when = datetime.fromisoformat(str(stamp)).astimezone(timezone.utc)
        except ValueError:
            continue
        if best is None or when > best[2]:
            best = (edition, record["number"], when)
    return best


def episode_number(edition: str, ledger: dict[str, int]) -> int:
    if edition in ledger:
        return ledger[edition]
    return max(ledger.values(), default=0) + 1


# state/covered.json remembers the stories each rendered episode cited, so the next
# ones do not repeat them (`drop_covered`, `apply_memory`):
#   {"version": 1, "editions": {"2026-12-02": {
#       "number": 12, "collected_at": "<ISO>", "rendered_at": "<ISO>",
#       "stories": [{"id": 3, "title": "...", "url": "...", "topic": "ai", "family": null,
#                    "articles": [{"url": "...", "title": "...", "summary": "..."}]}]}}}
# Episodes older than `edition.memory_days` are pruned when `render` writes it.
COVERAGE_VERSION = 1


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _clean_coverage(record: Any) -> dict[str, Any] | None:
    """One edition of covered.json as the engine expects it, or None if unusable.

    The file is state the engine writes, but a hand edit or an older format must not
    stop every `collect`: wrong types are dropped instead of trusted.
    """
    if not isinstance(record, dict):
        return None
    number = record.get("number")
    if isinstance(number, str) and number.isdigit():
        number = int(number)
    when = _coverage_time(record)
    if isinstance(number, bool) or not isinstance(number, int) or when is None:
        return None
    stories = []
    for story in record.get("stories") if isinstance(record.get("stories"), list) else []:
        if not isinstance(story, dict):
            continue
        articles = [
            {key: _text(article.get(key)) for key in ("url", "title", "summary", "source_id", "source_name", "kind")}
            for article in (story.get("articles") if isinstance(story.get("articles"), list) else [])
            if isinstance(article, dict)
        ]
        if not articles and (_text(story.get("url")) or _text(story.get("title"))):
            articles = [{"url": _text(story.get("url")), "title": _text(story.get("title")), "summary": ""}]
        stories.append(
            {
                **story,
                "title": _text(story.get("title")),
                "url": _text(story.get("url")),
                "topic": _text(story.get("topic")) or None,
                "family": _text(story.get("family")) or None,
                "articles": articles,
            }
        )
    return {**record, "number": number, "when": when, "stories": stories}


def load_coverage(home: Path) -> dict[str, dict[str, Any]]:
    """Edition → what its episode covered, each with its time as `when`.

    Empty when there is no readable file; unusable editions are left out.
    """
    path = home / STATE_DIR / "covered.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    editions = data.get("editions") if isinstance(data, dict) else None
    if not isinstance(editions, dict):
        return {}
    clean = {str(key): _clean_coverage(value) for key, value in editions.items()}
    return {key: value for key, value in clean.items() if value is not None}


def _coverage_time(record: dict[str, Any]) -> datetime | None:
    for key in ("collected_at", "rendered_at"):
        try:
            return datetime.fromisoformat(str(record[key])).astimezone(timezone.utc)
        except (KeyError, TypeError, ValueError):
            continue
    return None


def _remembered(
    coverage: dict[str, dict[str, Any]], now: datetime, memory_days: float
) -> dict[str, dict[str, Any]]:
    """The editions within `memory_days` of `now`, and always the most recent one.

    Keeping the last episode whatever its age means a weekly show with `memory_days: 7`
    does not forget it when the next run starts a few minutes late.
    """
    if memory_days <= 0 or not coverage:
        return {}
    newest = max(coverage, key=lambda key: (coverage[key]["when"], key))
    limit = timedelta(days=memory_days)
    return {
        key: record
        for key, record in coverage.items()
        if key == newest or now - record["when"] <= limit
    }


def recent_coverage(
    home: Path, now: datetime, memory_days: float, exclude: str | None = None
) -> list[dict[str, Any]]:
    """Covered episodes to remember when collecting (see `_remembered`), newest first.

    `exclude` leaves out the edition being collected again.
    """
    coverage = {key: record for key, record in load_coverage(home).items() if key != exclude}
    history = [
        {"edition": edition, "number": record["number"], "when": record["when"], "stories": record["stories"]}
        for edition, record in _remembered(coverage, now, memory_days).items()
    ]
    return sorted(history, key=lambda episode: (episode["when"], episode["edition"]), reverse=True)


def record_coverage(
    home: Path,
    edition: str,
    number: int,
    collected_at: str | None,
    stories: dict[int, dict[str, Any]],
    memory_days: float,
) -> None:
    """Called by `render`: remember the stories the episode cited, and forget old episodes.

    `stories` maps the cited source ids to their entries in selected.json. Rendering an
    edition again replaces its record. With `memory_days: 0` the file is left as it is.
    """
    if memory_days <= 0:
        return
    now = datetime.now(timezone.utc)
    coverage = {key: record for key, record in load_coverage(home).items() if key != edition}
    coverage[edition] = {
        "number": int(number),
        "collected_at": collected_at,
        "rendered_at": iso(now),
        "stories": [
            {
                "id": source_id,
                "title": story.get("title", ""),
                "url": story.get("url", ""),
                "topic": story.get("topic"),
                "family": story.get("family"),
                "source_name": story.get("source_name", ""),
                # Earlier episodes that already carried it: a repeat the score let through.
                "covered_in": [entry.get("number") for entry in story.get("covered_in") or []],
                "articles": [
                    {
                        key: item.get(key, "")
                        for key in ("url", "title", "summary", "source_id", "source_name", "kind")
                    }
                    for item in story.get("items") or [story]
                ],
            }
            for source_id, story in sorted(stories.items())
        ],
    }
    coverage[edition]["when"] = _coverage_time(coverage[edition])
    kept = _remembered(coverage, now, memory_days)
    path = home / STATE_DIR / "covered.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    editions = {
        key: {name: value for name, value in record.items() if name != "when"}
        for key, record in sorted(kept.items())
    }
    temp.write_text(
        json.dumps({"version": COVERAGE_VERSION, "editions": editions}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp.replace(path)
