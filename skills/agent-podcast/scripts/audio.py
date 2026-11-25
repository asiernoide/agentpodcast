"""Text-to-speech and audio assembly for Agent Podcast.

Edge TTS is the default provider because it is free and needs no key. Any
other engine can be used through `audio.provider: command` with an argv
template. ffmpeg does the conversion, concatenation and loudness normalisation.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any
from urllib.parse import quote

from core import (
    TTS_DEFAULTS,
    ConfigError,
    episode_number,
    load_ledger,
    load_source_map,
    parse_script,
    save_ledger,
    validate_script,
    VERSION,
)

SPACE_RE = re.compile(r"\s+")
SOURCES_RE = re.compile(r"\[Sources:[^\]]*\]", re.I)


class AudioError(RuntimeError):
    """Synthesis or assembly failed."""


def run(command: list[str], timeout: int = 300) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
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


def clean_text(text: str, replacements: dict[str, str]) -> str:
    text = text.replace("*", "").replace("_", "")
    text = text.replace("«", "").replace("»", "")
    text = text.replace("…", "...")
    text = SOURCES_RE.sub("", text)
    for source, target in sorted(replacements.items(), key=lambda pair: len(pair[0]), reverse=True):
        text = text.replace(source, target)
    return SPACE_RE.sub(" ", text).strip()


def edge_command() -> list[str]:
    executable = shutil.which("edge-tts")
    if executable:
        return [executable]
    return [sys.executable, "-m", "edge_tts"]


def synth_edge(text: str, voice: str, rate: str, pitch: str, out_mp3: Path, retries: int = 3) -> None:
    command = edge_command() + [
        "--voice",
        voice,
        f"--rate={rate or '+0%'}",
        f"--pitch={pitch or '+0Hz'}",
        "--text",
        text,
        "--write-media",
        str(out_mp3),
    ]
    last: Exception | None = None
    for attempt in range(retries):
        try:
            run(command, timeout=120)
            if out_mp3.exists() and out_mp3.stat().st_size > 0:
                return
            last = AudioError("edge-tts produced no audio")
        except (AudioError, subprocess.TimeoutExpired) as exc:
            last = exc
    raise AudioError(f"could not synthesise {text[:60]!r}: {last}")


def synth_command(text: str, voice: str, out_mp3: Path, template: list[str]) -> None:
    command = [
        part.format(text=text, voice=voice, out=str(out_mp3))
        for part in template
    ]
    if not any("{out}" in part for part in template):
        raise ConfigError("audio.command must contain `{out}` so the engine knows where to write")
    run(command, timeout=180)
    if not out_mp3.exists() or out_mp3.stat().st_size == 0:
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
    try:
        with opener(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:600]
        if secret:
            body = body.replace(secret, "***")
        body = SPACE_RE.sub(" ", body).strip()
        raise AudioError(f"provider returned HTTP {exc.code}: {body}") from None
    except urllib.error.URLError as exc:
        raise AudioError(f"provider request failed: {exc.reason}") from None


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
            str(out_wav),
        ]
    )


def to_wav(source: Path, target: Path) -> None:
    ffmpeg = require("ffmpeg")
    run([ffmpeg, "-y", "-i", str(source), "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(target)])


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


def render(
    home: Path,
    show: dict[str, Any],
    script_path: Path,
    out_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    text = script_path.read_text(encoding="utf-8")
    meta, blocks = parse_script(text, show["hosts"])
    edition = str(meta.get("edition") or script_path.stem).strip()
    edition_dir = home / "data" / edition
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
        print(f"\n{len([s for s in segments if s['kind'] == 'line'])} lines, {words} words, ~{words / 150:.1f} min")
        return {"dry_run": True, "words": words, "segments": len(segments)}

    ledger = load_ledger(home)
    number = episode_number(edition, ledger)
    subtitle = str(meta.get("subtitle") or "").strip()
    title = f"{show['show']['title']} #{number}"
    if subtitle:
        title = f"{title} · {subtitle}"

    work = home / "cache" / "tts" / edition
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    pauses = show["audio"]
    silence_line = work / "silence_line.wav"
    silence_block = work / "silence_block.wav"
    silence(int(pauses["line_pause_ms"]), silence_line)
    silence(int(pauses["block_pause_ms"]), silence_block)

    voices = {host["name"]: host for host in show["hosts"]}
    entries: list[Path] = []
    provider = pauses["provider"]
    for index, segment in enumerate(segments):
        if segment["kind"] == "block":
            if entries:
                entries.append(silence_block)
            continue
        host = voices.get(segment["speaker"])
        if host is None:
            raise AudioError(f"no voice configured for {segment['speaker']}")
        mp3 = work / f"segment_{index:04d}{'.wav' if provider == 'gemini' else '.mp3'}"
        wav = work / f"segment_{index:04d}.wav"
        print(f"  [{index:04d}] {segment['speaker']}: {segment['text'][:70]}...", file=sys.stderr)
        if provider == "edge":
            synth_edge(segment["text"], host["voice"], host["rate"], host["pitch"], mp3)
        elif provider == "command":
            synth_command(segment["text"], host["voice"], mp3, pauses["command"])
        else:
            synth_http(provider, segment["text"], host, pauses, mp3)
        to_wav(mp3, wav)
        entries.append(wav)
        entries.append(silence_line)

    list_file = work / "concat.txt"
    list_file.write_text(
        "\n".join(f"file '{path.resolve()}'" for path in entries) + "\n",
        encoding="utf-8",
    )
    ffmpeg = require("ffmpeg")
    target = out_path or (home / "output" / f"{edition}.mp3")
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
            f"loudnorm=I={pauses['loudness']}:TP=-1.5:LRA=11",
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

    ledger[edition] = number
    save_ledger(home, ledger)
    return {
        "title": title,
        "number": number,
        "path": str(target),
        "sources": str(sources_file),
        "duration": round(duration, 1),
        "words": words,
    }
