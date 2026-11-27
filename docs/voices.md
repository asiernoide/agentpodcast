# Voices

Each host has its own voice. The provider is set once for the show in `audio.provider`; the voice, and optionally `rate` and `pitch`, per host in `hosts`.

| `audio.provider` | Key | Notes |
|------------------|-----|-------|
| `edge` (default) | none | Free. `voices --locale en-GB` lists the voices. `rate` and `pitch` per host. |
| `openai` | `OPENAI_API_KEY` | `rate` maps to speed. `base_url` also points it at any OpenAI-compatible server, local ones included. |
| `elevenlabs` | `ELEVENLABS_API_KEY` | Voice IDs from your dashboard. `rate` maps to speed; `voice_settings` passes through. |
| `gemini` | `GEMINI_API_KEY` | Prebuilt voice names (`Kore`, `Puck`...). |
| `command` | none | Any local TTS CLI: `espeak-ng`, `say`, Piper... |

Keys live in the environment, never in YAML. Default models, `base_url`, `voice_settings` and the `command` placeholders are documented in [`config.md`](../skills/agent-podcast/references/config.md#tts-providers).

## Choosing a voice

With Edge, list the voices for the show language and try two or three:

```bash
uv run scripts/agentpodcast.py voices --locale es-ES
```

For the hosted providers, copy the voice name or ID from their documentation or dashboard.

Tips:

- **Contrast helps.** Two hosts are easier to follow with clearly different voices; a small `pitch` change (`"-8Hz"`) on Edge separates two similar ones.
- **Match the locale to the language.** A voice reads its own locale best; a mismatch is the most common source of odd pronunciation.
- **Fix names with `audio.replacements`.** It substitutes text before synthesis (`"API": "A P I"`) for names or abbreviations a voice gets wrong.
- **Changing a voice is cheap.** Lines are cached by text and voice, so a second render only synthesises what changed.

Problems with a provider (401, 404, a retired model, rate or pitch ignored) are covered in [`troubleshooting.md`](../skills/agent-podcast/references/troubleshooting.md).
