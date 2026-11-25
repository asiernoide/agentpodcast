# Changelog

All notable changes to this project are documented here. The format is
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.2] - 2026-11-25

### Changed

- Added a compact use-case illustration to the README: four feeds, two hosts and Telegram delivery with Hermes.
- Fixed the documented path of the sources file: `data/<edition>/sources.md`.

## [0.1.1] - 2026-11-25

### Added

- ElevenLabs, OpenAI and Gemini TTS providers. Keys are read from the environment and never stored in YAML.
- `base_url` for OpenAI-compatible endpoints and `voice_settings` for ElevenLabs.
- A worked example with six public feeds and Mermaid diagrams.

### Changed

- `audio.provider` now accepts `openai`, `elevenlabs` and `gemini`; `command` remains the escape hatch for anything else.

## [0.1.0] - 2026-11-25

### Added

- `init`: scaffold a self-contained show directory from templates.
- `doctor`: validate configuration, feeds, ffmpeg, TTS and disk space.
- `collect`: fetch RSS/Atom feeds and GitHub releases, score, cluster and select.
- `brief`: render the dossier the agent writes from.
- `check`: validate script structure, speakers, sources, length and figures.
- `render`: Edge TTS or a custom command, per-host voices, loudness normalisation,
  ID3 tags and a sources file.
- `voices`: list Edge voices by locale.
- `state`: episode ledger.
- Hermes skill with a daily blueprint; the same SKILL.md works with any agent
  that can read instructions and run commands.
