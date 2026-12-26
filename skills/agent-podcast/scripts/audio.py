"""Text-to-speech and audio assembly for Agent Podcast.

Edge TTS is the default provider because it is free and needs no key. OpenAI,
ElevenLabs and Gemini are called over HTTPS with the user's own key, and any
other engine can be used through `audio.provider: command` with an argv
template. ffmpeg does the conversion, concatenation and loudness normalisation.

Synthesised lines are cached by content in cache/tts/<edition>/, so a second
render of the same edition only pays for the lines that changed.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from core import (
    CACHE_DIR,
    DATA_DIR,
    OUTPUT_DIR,
    TEXT_ENCODING,
    TTS_DEFAULTS,
    WORDS_PER_MINUTE,
    ConfigError,
    collected_at,
    episode_number,
    load_ledger,
    load_source_map,
    parse_script,
    record_coverage,
    record_episode,
    script_edition,
    validate_script,
)

SPACE_RE = re.compile(r"\s+")
SOURCES_RE = re.compile(r"\[Sources:[^\]]*\]", re.I)
PLACEHOLDER_RE = re.compile(r"\{(text|voice|out)\}")


class AudioError(RuntimeError):
    """Synthesis or assembly failed."""


def run(
    command: list[str], timeout: int = 300, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    # UTF-8 explicitly: the default is the locale code page (cp1252 on most Windows
    # machines), which cannot encode most non-Latin text sent on stdin and can fail to
    # decode a tool's UTF-8 output. `replace` keeps an odd byte in a log from crashing.
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        input=stdin,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[-400:]
        raise AudioError(f"{Path(command[0]).name} failed: {detail}")
    return result


def require(binary: str) -> str:
    path = shutil.which(binary)
    if not path:
        raise AudioError(
            f"`{binary}` is not on PATH. Install ffmpeg first "
            "(macOS: brew install ffmpeg; Debian: apt install ffmpeg)."
        )
    return path


_CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def _replacement_pattern(source: str) -> str:
    left = r"(?<!\w)" if source[0].isalnum() and not _CJK_CHAR_RE.match(source[0]) else ""
    right = r"(?!\w)" if source[-1].isalnum() and not _CJK_CHAR_RE.match(source[-1]) else ""
    return f"{left}{re.escape(source)}{right}"


def clean_text(text: str, replacements: dict[str, str]) -> str:
    text = text.replace("*", "").replace("_", "")
    text = text.replace("«", "").replace("»", "")
    text = text.replace("…", "...")
    text = SOURCES_RE.sub("", text)
    entries = sorted(
        ((source, target) for source, target in replacements.items() if source),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
    if entries:
        pattern = re.compile("|".join(_replacement_pattern(source) for source, _ in entries))
        text = pattern.sub(lambda match: replacements[match.group(0)], text)
    return SPACE_RE.sub(" ", text).strip()


def edge_command() -> list[str]:
    executable = shutil.which("edge-tts")
    if executable:
        return [executable]
    return [sys.executable, "-m", "edge_tts"]


# Seconds to wait before each new attempt. Edge drops connections now and then
# (`ConnectionClosedBeforeAudio`); retrying straight away tends to hit the same drop.
EDGE_RETRY_DELAYS = (2.0, 5.0, 10.0)


def synth_edge(text: str, voice: str, rate: str, pitch: str, out_mp3: Path, retries: int = 4) -> None:
    command = edge_command() + [
        "--voice",
        voice,
        f"--rate={rate or '+0%'}",
        f"--pitch={pitch or '+0Hz'}",
        f"--text={text}",
        "--write-media",
        str(out_mp3),
    ]
    last: Exception | None = None
    for attempt in range(retries):
        if attempt:
            time.sleep(EDGE_RETRY_DELAYS[min(attempt, len(EDGE_RETRY_DELAYS)) - 1])
        try:
            run(command, timeout=120)
            if out_mp3.exists() and out_mp3.stat().st_size > 0:
                return
            last = AudioError("edge-tts produced no audio")
        except (AudioError, subprocess.TimeoutExpired) as exc:
            last = exc
    raise AudioError(f"could not synthesise {text[:60]!r}: {last}")


def synth_command(text: str, voice: str, out: Path, template: list[str]) -> None:
    """Run a local TTS command. Without a `{text}` placeholder, the text goes to stdin."""
    if not any("{out}" in part for part in template):
        raise ConfigError("audio.command must contain `{out}` so the engine knows where to write")
    values = {"text": text, "voice": voice, "out": str(out)}
    # One pass, so a line that happens to contain "{voice}" is not substituted twice.
    command = [PLACEHOLDER_RE.sub(lambda match: values[match.group(1)], part) for part in template]
    uses_stdin = not any("{text}" in part for part in template)
    run(command, timeout=180, stdin=text if uses_stdin else None)
    if not out.exists() or out.stat().st_size == 0:
        raise AudioError(f"the command provider produced no audio for {text[:60]!r}")


# --------------------------------------------------------------------------- #
# Hosted providers
# --------------------------------------------------------------------------- #
def _api_key(provider: str, settings: dict[str, Any]) -> str:
    env_name = settings.get("api_key_env") or TTS_DEFAULTS[provider]["api_key_env"]
    key = os.environ.get(env_name, "").strip()
    if not key:
        raise ConfigError(
            f"{provider} needs an API key: set {env_name} in the environment "
            "(never in show.yaml)."
        )
    return key


def _write_audio(data: bytes, path: Path) -> None:
    if not data:
        raise AudioError("the provider returned no audio")
    path.write_bytes(data)
    if not path.exists() or path.stat().st_size == 0:
        raise AudioError("the provider returned an empty audio file")


# Seconds to wait before each new attempt, when the provider does not ask for longer.
HTTP_RETRY_DELAYS = (2.0, 5.0, 10.0)
# A provider that asks for a longer wait than this is out of quota rather than busy.
RETRY_AFTER_LIMIT = 60.0


def _retry_after(headers: Any) -> float:
    """The seconds a `Retry-After` header asks for (a number or a date), or 0."""
    value = str((headers or {}).get("Retry-After") or "").strip()
    if re.fullmatch(r"\d+(\.\d+)?", value):
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return 0.0
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def _post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    *,
    secret: str = "",
    timeout: int = 180,
    opener: Any = None,
) -> bytes:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
    )
    request.add_header("Content-Type", "application/json")
    for name, value in headers.items():
        request.add_header(name, value)
    opener = opener or urllib.request.urlopen
    for delay in (*HTTP_RETRY_DELAYS, None):
        try:
            with opener(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:600]
            if secret:
                body = body.replace(secret, "***")
            body = SPACE_RE.sub(" ", body).strip()
            error = AudioError(f"provider returned HTTP {exc.code}: {body}")
            # Anything else in the 400s, such as a wrong key or voice, fails the same way again.
            temporary = exc.code == 429 or exc.code >= 500
            wait = _retry_after(exc.headers)
        except (OSError, http.client.HTTPException) as exc:  # includes URLError and timeouts
            error = AudioError(f"provider request failed: {getattr(exc, 'reason', None) or exc}")
            temporary = True
            wait = 0.0
        if delay is None or not temporary or wait > RETRY_AFTER_LIMIT:
            raise error
        wait = max(wait, delay)
        print(f"  ! {error}; trying again in {wait:.0f} s", file=sys.stderr)
        time.sleep(wait)
    raise AssertionError("unreachable")


def _speed_from_rate(rate: str | None, low: float = 0.25, high: float = 4.0) -> float:
    if not rate:
        return 1.0
    match = re.match(r"^([+-]?\d+(?:\.\d+)?)%$", str(rate).strip())
    if not match:
        return 1.0
    return max(low, min(high, 1.0 + float(match.group(1)) / 100.0))


def synth_openai(
    text: str,
    host: dict[str, Any],
    settings: dict[str, Any],
    out_mp3: Path,
    opener: Any = None,
) -> None:
    """OpenAI audio/speech, or any API that implements the same endpoint."""
    key = _api_key("openai", settings)
    base = (settings.get("base_url") or TTS_DEFAULTS["openai"]["base_url"]).rstrip("/")
    payload: dict[str, Any] = {
        "model": settings.get("model") or TTS_DEFAULTS["openai"]["model"],
        "voice": host["voice"],
        "input": text,
        "response_format": "mp3",
    }
    speed = _speed_from_rate(host.get("rate"))
    if abs(speed - 1.0) > 0.001:
        payload["speed"] = round(speed, 3)
    body = _post_json(
        f"{base}/audio/speech",
        payload,
        {"Authorization": f"Bearer {key}", "Accept": "audio/mpeg"},
        secret=key,
        opener=opener,
    )
    _write_audio(body, out_mp3)


def synth_elevenlabs(
    text: str,
    host: dict[str, Any],
    settings: dict[str, Any],
    out_mp3: Path,
    opener: Any = None,
) -> None:
    key = _api_key("elevenlabs", settings)
    base = (settings.get("base_url") or TTS_DEFAULTS["elevenlabs"]["base_url"]).rstrip("/")
    voice_id = quote(str(host["voice"]), safe="")
    payload: dict[str, Any] = {
        "text": text,
        "model_id": settings.get("model") or TTS_DEFAULTS["elevenlabs"]["model"],
    }
    voice_settings = dict(settings.get("voice_settings") or {})
    speed = _speed_from_rate(host.get("rate"), low=0.7, high=1.2)
    if abs(speed - 1.0) > 0.001 and "speed" not in voice_settings:
        voice_settings["speed"] = round(speed, 3)
    if voice_settings:
        payload["voice_settings"] = voice_settings
    body = _post_json(
        f"{base}/text-to-speech/{voice_id}?output_format=mp3_44100_128",
        payload,
        {"xi-api-key": key, "Accept": "audio/mpeg"},
        secret=key,
        opener=opener,
    )
    _write_audio(body, out_mp3)


def _gemini_audio(payload: dict[str, Any]) -> tuple[bytes, str]:
    blocks: list[dict[str, Any]] = []
    output_audio = payload.get("output_audio")
    if isinstance(output_audio, dict):
        blocks.append(output_audio)
    for step in payload.get("steps") or []:
        if not isinstance(step, dict):
            continue
        for block in step.get("content") or []:
            if isinstance(block, dict):
                blocks.append(block)
    for block in blocks:
        data = block.get("data")
        if not data:
            continue
        try:
            decoded = base64.b64decode(data)
        except (ValueError, TypeError):
            continue
        if decoded:
            mime = str(block.get("mime_type") or block.get("mimeType") or "audio/wav")
            return decoded, mime
    raise AudioError("gemini returned no audio block")


def _mime_rate(mime: str) -> int | None:
    match = re.search(r"(?:rate|sample_rate)=(\d+)", mime)
    return int(match.group(1)) if match else None


def _wrap_pcm(data: bytes, path: Path, rate: int = 24000) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(data)


def synth_gemini(
    text: str,
    host: dict[str, Any],
    settings: dict[str, Any],
    out_wav: Path,
    opener: Any = None,
) -> None:
    key = _api_key("gemini", settings)
    base = (settings.get("base_url") or TTS_DEFAULTS["gemini"]["base_url"]).rstrip("/")
    payload = {
        "model": settings.get("model") or TTS_DEFAULTS["gemini"]["model"],
        "input": [
            {
                "type": "user_input",
                "content": [{"type": "text", "text": text}],
            }
        ],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": host["voice"]}]},
    }
    body = _post_json(
        f"{base}/interactions",
        payload,
        {"x-goog-api-key": key},
        secret=key,
        opener=opener,
    )
    try:
        response = json.loads(body)
    except json.JSONDecodeError as exc:
        raise AudioError(f"gemini returned a non-JSON response: {body[:200]!r}") from exc
    audio_data, mime = _gemini_audio(response)
    if "l16" in mime.casefold() or "pcm" in mime.casefold():
        _wrap_pcm(audio_data, out_wav, _mime_rate(mime) or 24000)
    else:
        _write_audio(audio_data, out_wav)


def synth_http(
    provider: str,
    text: str,
    host: dict[str, Any],
    settings: dict[str, Any],
    out: Path,
    opener: Any = None,
) -> None:
    if provider == "openai":
        synth_openai(text, host, settings, out, opener=opener)
    elif provider == "elevenlabs":
        synth_elevenlabs(text, host, settings, out, opener=opener)
    elif provider == "gemini":
        synth_gemini(text, host, settings, out, opener=opener)
    else:
        raise AudioError(f"unknown TTS provider: {provider}")


def silence(duration_ms: int, out_wav: Path) -> None:
    ffmpeg = require("ffmpeg")
    tmp = out_wav.with_name(f".{out_wav.stem}.tmp{out_wav.suffix}")
    try:
        run(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=24000:cl=mono",
                "-t",
                f"{duration_ms / 1000:.3f}",
                "-c:a",
                "pcm_s16le",
                str(tmp),
            ]
        )
        tmp.replace(out_wav)
    finally:
        tmp.unlink(missing_ok=True)


def to_wav(source: Path, target: Path) -> None:
    ffmpeg = require("ffmpeg")
    tmp = target.with_name(f".{target.stem}.tmp{target.suffix}")
    try:
        run([ffmpeg, "-y", "-i", str(source), "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(tmp)])
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def tag_mp3(mp3: Path, title: str, artist: str, album: str, track: int, date: str) -> None:
    ffmpeg = require("ffmpeg")
    tagged = mp3.with_name(mp3.stem + ".tagged.mp3")
    run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(mp3),
            "-c",
            "copy",
            "-metadata",
            f"title={title}",
            "-metadata",
            f"artist={artist}",
            "-metadata",
            f"album={album}",
            "-metadata",
            f"track={track}",
            "-metadata",
            f"date={date}",
            "-id3v2_version",
            "3",
            str(tagged),
        ]
    )
    if not tagged.exists() or tagged.stat().st_size == 0:
        raise AudioError("ffmpeg could not write the ID3 tags")
    tagged.replace(mp3)


def probe_duration(path: Path) -> float:
    ffprobe = require("ffprobe")
    result = run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ]
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 0.0


def concat_entry(path: Path) -> str:
    """One line of an ffmpeg concat list.

    Inside single quotes the concat demuxer takes everything literally, so a quote
    in the path (`C:\\Users\\O'Brien`) closes the string, is escaped outside it and
    reopens it: `'\\''`, as in POSIX shells.
    """
    quoted = str(path.resolve()).replace("'", "'\\''")
    return f"file '{quoted}'"


def segments_from_blocks(blocks: list[dict[str, Any]], replacements: dict[str, str]) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    for block in blocks:
        segments.append({"kind": "block", "title": block["title"]})
        for line in block["lines"]:
            text = clean_text(line["text"], replacements)
            if text:
                segments.append({"kind": "line", "speaker": line["speaker"], "text": text})
    return segments


def write_sources(edition_dir: Path, title: str, blocks: list[dict[str, Any]], sources: dict[int, dict[str, Any]]) -> Path:
    seen: list[int] = []
    for block in blocks:
        for source_id in block["sources"]:
            if source_id not in seen:
                seen.append(source_id)
    lines = [f"# Sources · {title}", ""]
    for source_id in seen:
        story = sources.get(source_id, {})
        lines.append(f"{source_id}. {story.get('title', '')} - {story.get('url', '')}")
    path = edition_dir / "sources.md"
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return path


def segment_key(text: str, host: dict[str, Any], settings: dict[str, Any]) -> str:
    """Everything that changes the sound of a line, hashed."""
    material = {
        "text": text,
        "voice": host["voice"],
        "rate": host.get("rate"),
        "pitch": host.get("pitch"),
        "provider": settings["provider"],
        "model": settings.get("model"),
        "base_url": settings.get("base_url"),
        "voice_settings": settings.get("voice_settings"),
        "command": settings.get("command"),
    }
    blob = json.dumps(material, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:20]


def synthesise(text: str, host: dict[str, Any], settings: dict[str, Any], raw: Path) -> None:
    provider = settings["provider"]
    if provider == "edge":
        synth_edge(text, host["voice"], host["rate"], host["pitch"], raw)
    elif provider == "command":
        synth_command(text, host["voice"], raw, settings["command"])
    else:
        synth_http(provider, text, host, settings, raw)


def prepare_cache(home: Path, edition: str) -> Path:
    """Return the edition's cache folder and drop the caches of other editions."""
    root = home / CACHE_DIR / "tts"
    root.mkdir(parents=True, exist_ok=True)
    for folder in root.iterdir():
        if folder.is_dir() and folder.name != edition:
            shutil.rmtree(folder, ignore_errors=True)
    work = root / edition
    work.mkdir(exist_ok=True)
    return work


def render(
    home: Path,
    show: dict[str, Any],
    script_path: Path,
    out_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    text = script_path.read_text(encoding=TEXT_ENCODING)
    meta, blocks = parse_script(text, show["hosts"])
    edition = script_edition(meta, script_path, home / DATA_DIR)
    if not edition:
        raise ConfigError(
            f"{script_path}: no `edition` in the frontmatter, and the file is not inside "
            "data/<edition>/. Add `edition: YYYY-MM-DD`."
        )
    edition_dir = home / DATA_DIR / edition
    sources = load_source_map(edition_dir)

    report = validate_script(text, show, sources)
    if report["errors"]:
        raise AudioError(
            "the script has structural errors; run `check` first:\n  - "
            + "\n  - ".join(report["errors"])
        )

    segments = segments_from_blocks(blocks, show["audio"]["replacements"])
    words = report["words"]
    if dry_run:
        for segment in segments:
            if segment["kind"] == "block":
                print(f"\n== {segment['title']}")
            else:
                print(f"  {segment['speaker']:<10} {segment['text'][:90]}")
        print(f"\n{len([s for s in segments if s['kind'] == 'line'])} lines, {words} words, ~{words / WORDS_PER_MINUTE:.1f} min")
        return {"dry_run": True, "words": words, "segments": len(segments)}

    ledger = load_ledger(home)
    number = episode_number(edition, ledger)
    subtitle = str(meta.get("subtitle") or "").strip()
    title = f"{show['show']['title']} #{number}"
    if subtitle:
        title = f"{title} · {subtitle}"

    settings = show["audio"]
    work = prepare_cache(home, edition)
    silence_line = work / f"silence_{int(settings['line_pause_ms'])}.wav"
    silence_block = work / f"silence_{int(settings['block_pause_ms'])}.wav"
    for path, duration in (
        (silence_line, settings["line_pause_ms"]),
        (silence_block, settings["block_pause_ms"]),
    ):
        if not path.exists():
            silence(int(duration), path)

    voices = {host["name"]: host for host in show["hosts"]}
    entries: list[Path] = []
    reused = 0
    for index, segment in enumerate(segments):
        if segment["kind"] == "block":
            if entries:
                entries.append(silence_block)
            continue
        host = voices.get(segment["speaker"])
        if host is None:
            raise AudioError(f"no voice configured for {segment['speaker']}")
        wav = work / f"{segment_key(segment['text'], host, settings)}.wav"
        if wav.exists() and wav.stat().st_size > 0:
            reused += 1
        else:
            print(f"  [{index:04d}] {segment['speaker']}: {segment['text'][:70]}", file=sys.stderr)
            # The provider decides the real format; ffmpeg reads the content, not the extension.
            raw_ext = "mp3" if settings["provider"] in {"edge", "openai", "elevenlabs"} else "wav"
            raw = work / f"{wav.stem}.raw.{raw_ext}"
            try:
                synthesise(segment["text"], host, settings, raw)
                to_wav(raw, wav)
            finally:
                raw.unlink(missing_ok=True)
        entries.append(wav)
        entries.append(silence_line)
    if reused:
        print(f"  reused {reused} cached line(s)", file=sys.stderr)

    list_file = work / "concat.txt"
    list_file.write_text(
        "\n".join(concat_entry(path) for path in entries) + "\n",
        encoding="utf-8",
    )
    ffmpeg = require("ffmpeg")
    target = out_path or (home / OUTPUT_DIR / f"{edition}.mp3")
    target.parent.mkdir(parents=True, exist_ok=True)
    run(
        [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-af",
            f"loudnorm=I={settings['loudness']}:TP=-1.5:LRA=11",
            "-ar",
            "44100",
            "-b:a",
            "128k",
            str(target),
        ],
        timeout=900,
    )

    artist = ", ".join(host["name"] for host in show["hosts"])
    tag_mp3(target, title, artist, show["show"]["title"], number, edition)
    sources_file = write_sources(edition_dir, title, blocks, sources)
    duration = probe_duration(target)

    # The collection time anchors the next episode's window (core.last_collection).
    record_episode(home, edition, number, collected_at(edition_dir))
    # The stories it cited are not news for the next episodes (core.apply_memory).
    cited = {source_id: sources[source_id] for source_id in report["used"]}
    record_coverage(home, edition, number, collected_at(edition_dir), cited, show["edition"]["memory_days"])
    return {
        "title": title,
        "number": number,
        "path": str(target),
        "sources": str(sources_file),
        "duration": round(duration, 1),
        "words": words,
        "reused": reused,
    }
