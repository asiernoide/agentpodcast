from __future__ import annotations

import base64
import http.client
import io
import json
import urllib.error
import wave
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest

import audio
import core
from helpers import make_show


class FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def capture(body: bytes):
    captured = {}

    def opener(request, timeout=None):
        captured["url"] = request.full_url
        captured["headers"] = {key.lower(): value for key, value in request.header_items()}
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(body)

    return captured, opener


def openai_settings(**overrides):
    settings = {
        "provider": "openai",
        "model": "",
        "api_key_env": "OPENAI_API_KEY",
        "base_url": "https://api.openai.com/v1",
        "voice_settings": {},
        "command": [],
    }
    settings.update(overrides)
    return settings


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
def test_external_provider_defaults_are_filled():
    show = make_show(audio={"provider": "openai"})
    assert show["audio"]["model"] == "gpt-4o-mini-tts"
    assert show["audio"]["api_key_env"] == "OPENAI_API_KEY"
    assert show["audio"]["base_url"] == "https://api.openai.com/v1"


def test_gemini_defaults_are_filled():
    show = make_show(audio={"provider": "gemini"})
    assert show["audio"]["model"] == "gemini-3.8-flash-tts"
    assert show["audio"]["api_key_env"] == "GEMINI_API_KEY"


def test_unknown_provider_is_rejected():
    with pytest.raises(core.ConfigError, match="audio.provider"):
        make_show(audio={"provider": "not-a-provider"})


def test_voice_settings_must_be_a_mapping():
    with pytest.raises(core.ConfigError, match="voice_settings"):
        make_show(audio={"provider": "elevenlabs", "voice_settings": ["bad"]})


# --------------------------------------------------------------------------- #
# Edge
# --------------------------------------------------------------------------- #
def fake_edge(monkeypatch, failures: int):
    """Edge that drops the connection `failures` times, then writes audio. No real sleeps."""
    calls = {"runs": 0, "sleeps": []}

    def run(command, timeout=300, stdin=None):
        calls["runs"] += 1
        if calls["runs"] <= failures:
            raise audio.AudioError("edge-tts failed: ConnectionClosedBeforeAudio")
        out = command[command.index("--write-media") + 1]
        with open(out, "wb") as handle:
            handle.write(b"ID3")

    monkeypatch.setattr(audio, "run", run)
    monkeypatch.setattr(audio, "edge_command", lambda: ["edge-tts"])
    monkeypatch.setattr(audio.time, "sleep", lambda seconds: calls["sleeps"].append(seconds))
    return calls


def test_edge_waits_longer_between_retries(monkeypatch, tmp_path):
    calls = fake_edge(monkeypatch, failures=2)
    out = tmp_path / "line.mp3"
    audio.synth_edge("Hello", "en-US-AvaMultilingualNeural", "+0%", "+0Hz", out)
    assert out.stat().st_size > 0
    assert calls["runs"] == 3
    assert calls["sleeps"] == [2.0, 5.0]


def test_edge_gives_up_after_the_last_retry(monkeypatch, tmp_path):
    calls = fake_edge(monkeypatch, failures=10)
    with pytest.raises(audio.AudioError, match="ConnectionClosedBeforeAudio"):
        audio.synth_edge("Hello", "en-US-AvaMultilingualNeural", "+0%", "+0Hz", tmp_path / "line.mp3")
    assert calls["runs"] == 4
    # No wait before the first attempt, none after the last one.
    assert calls["sleeps"] == [2.0, 5.0, 10.0]


def test_edge_does_not_wait_when_the_first_attempt_works(monkeypatch, tmp_path):
    calls = fake_edge(monkeypatch, failures=0)
    audio.synth_edge("Hello", "en-US-AvaMultilingualNeural", "+0%", "+0Hz", tmp_path / "line.mp3")
    assert calls["sleeps"] == []


# --------------------------------------------------------------------------- #
# OpenAI
# --------------------------------------------------------------------------- #
def test_openai_request_shape(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    captured, opener = capture(b"ID3fake")
    out = tmp_path / "out.mp3"
    audio.synth_openai(
        "Hello there",
        {"voice": "alloy", "rate": "+10%"},
        openai_settings(),
        out,
        opener=opener,
    )
    assert captured["url"] == "https://api.openai.com/v1/audio/speech"
    assert captured["headers"]["authorization"] == "Bearer sk-test"
    assert captured["body"]["model"] == "gpt-4o-mini-tts"
    assert captured["body"]["voice"] == "alloy"
    assert captured["body"]["input"] == "Hello there"
    assert captured["body"]["speed"] == 1.1
    assert out.read_bytes() == b"ID3fake"


def test_openai_compatible_base_url(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_TTS_KEY", "local")
    captured, opener = capture(b"ID3fake")
    audio.synth_openai(
        "Hi",
        {"voice": "alloy"},
        openai_settings(base_url="http://localhost:8000/v1", api_key_env="LOCAL_TTS_KEY"),
        tmp_path / "out.mp3",
        opener=opener,
    )
    assert captured["url"] == "http://localhost:8000/v1/audio/speech"


# --------------------------------------------------------------------------- #
# ElevenLabs
# --------------------------------------------------------------------------- #
def test_elevenlabs_request_shape(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "xi-test")
    captured, opener = capture(b"ID3fake")
    settings = {
        "provider": "elevenlabs",
        "model": "",
        "api_key_env": "ELEVENLABS_API_KEY",
        "base_url": "https://api.elevenlabs.io/v1",
        "voice_settings": {"stability": 0.4},
        "command": [],
    }
    audio.synth_elevenlabs(
        "Hello",
        {"voice": "JBFqnCBsd6RMkjVDRZzb", "rate": "+0%"},
        settings,
        tmp_path / "out.mp3",
        opener=opener,
    )
    assert (
        captured["url"]
        == "https://api.elevenlabs.io/v1/text-to-speech/JBFqnCBsd6RMkjVDRZzb?output_format=mp3_44100_128"
    )
    assert captured["headers"]["xi-api-key"] == "xi-test"
    assert captured["body"]["model_id"] == "eleven_multilingual_v2"
    assert captured["body"]["voice_settings"] == {"stability": 0.4}


# --------------------------------------------------------------------------- #
# Gemini
# --------------------------------------------------------------------------- #
def gemini_response(data: bytes, mime: str) -> bytes:
    return json.dumps(
        {
            "steps": [
                {
                    "content": [
                        {
                            "type": "audio",
                            "mime_type": mime,
                            "data": base64.b64encode(data).decode("ascii"),
                        }
                    ]
                }
            ]
        }
    ).encode("utf-8")


def test_gemini_writes_wav(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-test")
    payload = b"RIFFfakeWAVE"
    captured, opener = capture(gemini_response(payload, "audio/wav"))
    settings = {
        "provider": "gemini",
        "model": "",
        "api_key_env": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "voice_settings": {},
        "command": [],
    }
    out = tmp_path / "out.wav"
    audio.synth_gemini("Hello", {"voice": "Kore"}, settings, out, opener=opener)
    assert captured["url"].endswith("/interactions")
    assert captured["headers"]["x-goog-api-key"] == "g-test"
    assert captured["body"]["model"] == "gemini-3.8-flash-tts"
    assert captured["body"]["response_format"] == {"type": "audio"}
    assert captured["body"]["generation_config"]["speech_config"] == [{"voice": "Kore"}]
    assert out.read_bytes() == payload


def test_gemini_wraps_raw_pcm(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-test")
    pcm = b"\x00\x00" * 160
    _, opener = capture(gemini_response(pcm, "audio/l16;rate=16000"))
    settings = {
        "provider": "gemini",
        "api_key_env": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
    }
    out = tmp_path / "out.wav"
    audio.synth_gemini("Hello", {"voice": "Kore"}, settings, out, opener=opener)
    with wave.open(str(out), "rb") as handle:
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
        assert handle.getframerate() == 16000
        assert handle.getnframes() == 160


# --------------------------------------------------------------------------- #
# Keys and errors
# --------------------------------------------------------------------------- #
def test_missing_key_names_the_environment_variable(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(core.ConfigError, match="OPENAI_API_KEY"):
        audio.synth_openai("Hi", {"voice": "alloy"}, openai_settings(), tmp_path / "out.mp3")


def test_error_message_redacts_the_key(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-key")

    def failing_opener(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url,
            401,
            "Unauthorized",
            {},
            io.BytesIO(b'{"error":"invalid key sk-secret-key"}'),
        )

    with pytest.raises(audio.AudioError) as error:
        audio.synth_openai(
            "Hi",
            {"voice": "alloy"},
            openai_settings(),
            tmp_path / "out.mp3",
            opener=failing_opener,
        )
    assert "sk-secret-key" not in str(error.value)
    assert "***" in str(error.value)


def http_error(code, headers=None, body=b'{"error":"overloaded"}'):
    return urllib.error.HTTPError("https://api.example/v1", code, "Error", headers or {}, io.BytesIO(body))


def flaky(monkeypatch, *failures):
    """An opener that raises each failure in turn, then answers with audio. No real sleeps."""
    calls = {"requests": 0, "sleeps": []}
    pending = list(failures)

    def opener(request, timeout=None):
        calls["requests"] += 1
        if pending:
            raise pending.pop(0)
        return FakeResponse(b"ID3fake")

    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-key")
    monkeypatch.setattr(audio.time, "sleep", lambda seconds: calls["sleeps"].append(seconds))
    return calls, opener


def speak(out, opener):
    audio.synth_openai("Hi", {"voice": "alloy"}, openai_settings(), out, opener=opener)


@pytest.mark.parametrize(
    "failure",
    [
        http_error(429),
        http_error(500),
        http_error(503),
        urllib.error.URLError("connection refused"),
        ConnectionResetError("reset by peer"),
        TimeoutError("timed out"),
        http.client.RemoteDisconnected("closed without a response"),
    ],
    ids=lambda failure: getattr(failure, "code", None) or type(failure).__name__,
)
def test_a_temporary_provider_error_is_retried(monkeypatch, tmp_path, failure):
    calls, opener = flaky(monkeypatch, failure)
    speak(tmp_path / "out.mp3", opener)
    assert (tmp_path / "out.mp3").read_bytes() == b"ID3fake"
    assert calls == {"requests": 2, "sleeps": [2.0]}


def test_provider_retries_end_with_the_redacted_error(monkeypatch, tmp_path):
    failures = [http_error(503, body=b"busy, sk-secret-key") for _ in range(9)]
    calls, opener = flaky(monkeypatch, *failures)
    with pytest.raises(audio.AudioError, match=r"HTTP 503: busy, \*\*\*$"):
        speak(tmp_path / "out.mp3", opener)
    assert calls == {"requests": 4, "sleeps": [2.0, 5.0, 10.0]}


@pytest.mark.parametrize("code", [400, 401, 403, 404, 422])
def test_a_permanent_provider_error_is_not_retried(monkeypatch, tmp_path, code):
    calls, opener = flaky(monkeypatch, http_error(code))
    with pytest.raises(audio.AudioError, match=f"HTTP {code}"):
        speak(tmp_path / "out.mp3", opener)
    assert calls == {"requests": 1, "sleeps": []}


def test_retry_after_sets_the_wait(monkeypatch, tmp_path):
    later = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=30), usegmt=True)
    calls, opener = flaky(
        monkeypatch,
        http_error(429, {"Retry-After": "20"}),
        http_error(503, {"Retry-After": later}),
        http_error(503, {"Retry-After": "soon"}),  # unreadable: the usual wait
    )
    speak(tmp_path / "out.mp3", opener)
    assert calls["sleeps"][0] == 20
    assert 25 < calls["sleeps"][1] <= 30
    assert calls["sleeps"][2] == 10.0


def test_retry_after_never_shortens_the_wait(monkeypatch, tmp_path):
    calls, opener = flaky(monkeypatch, http_error(429, {"Retry-After": "0"}))
    speak(tmp_path / "out.mp3", opener)
    assert calls["sleeps"] == [2.0]


def test_a_long_retry_after_fails_at_once(monkeypatch, tmp_path):
    calls, opener = flaky(monkeypatch, http_error(429, {"Retry-After": "3600"}))
    with pytest.raises(audio.AudioError, match="HTTP 429"):
        speak(tmp_path / "out.mp3", opener)
    assert calls == {"requests": 1, "sleeps": []}


def test_rate_to_speed():
    assert audio._speed_from_rate("+10%") == pytest.approx(1.1)
    assert audio._speed_from_rate("-20%") == pytest.approx(0.8)
    assert audio._speed_from_rate("+0%") == pytest.approx(1.0)
    assert audio._speed_from_rate("nonsense") == 1.0
    assert audio._speed_from_rate("+900%") == 4.0


def test_clean_text_replacements_respect_word_boundaries_and_single_pass():
    assert (
        audio.clean_text(
            "The US signed the USB deal in CAPITAL letters, says Macron.",
            {"US": "U S", "API": "A P I", "Mac": "Mak"},
        )
        == "The U S signed the USB deal in CAPITAL letters, says Macron."
    )
    assert (
        audio.clean_text("GitHub and Git", {"GitHub": "Git Hub", "Git": "Guit"})
        == "Git Hub and Guit"
    )
    assert (
        audio.clean_text("東京都と京都", {"京都": "キョウト"})
        == "東キョウトとキョウト"
    )
