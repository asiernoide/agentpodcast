# Changelog

All notable changes to this project are documented here. The format is
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
