# Changelog

All notable changes to this project are documented here. The format is
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-11-28

### Added

- Issue templates for bug reports and feature requests, with links to the troubleshooting guide and the configuration reference. They set the GitHub issue type (`Bug` or `Feature`) as well as the label.
- A `docs/` folder with guides for people: architecture, how stories are selected, install (including Windows and running without `uv`), scheduling, voices, a worked example and contributing.
- CI also runs on Windows, with Python 3.10 and 3.13. Its token is read-only, and Dependabot keeps its actions up to date.
- `SKILL.md` gives the Windows commands for running without `uv` (the venv keeps its interpreter in `Scripts\`, not `bin/`).

### Changed

- **The collection window follows the cadence.** By default (`edition.window: since_last`) an episode covers the time since the last rendered episode was collected, plus `overlap_hours` (12). A daily show keeps its 36-hour window; a show every three days now sees all 84 hours instead of losing the first two days, and a missed run is covered by the next one. The first episode uses `window_hours`; after a long break one episode is capped at `max_window_hours` (168), and `doctor` warns so the agent can ask first. `edition.window: fixed` and `collect --hours` keep the old behaviour. (#27)
- **Inside a window anchored on the last episode, age does not affect the score.** The window already holds only the news since then, so the most important stories of the period win, whatever their day or hour. Windows counted back from now (the first episode, `collect --hours`, `fixed` mode) still favour newer stories, with `half_life_hours` now defaulting to half the window (18 h for 36 h). (#27)
- `brief.md` lists every article clustered into a story, newest first, with its date, link and summary, and points out the newest one when it is not the headline. The figure check accepts figures from any of them. Before, the brief only named the other sources, and could skip one of them.
- `collect` prints the window and why, `selected.json` and `candidates.json` record it, and `brief.md` tells the writer which period the stories cover. `state/editions.json` records when each episode's stories were collected and when it was rendered; older files with only episode numbers keep working. (#27)
- The README is shorter: a simplified diagram of the episode loop, install and quickstart, and links to `docs/` for the details. The detailed architecture diagram and the scheduled-run sequence moved to `docs/architecture.md`.
- The first-run interview uses the agent's structured question tool when it has one (such as `AskUserQuestion` in Claude Code), in a few rounds with suggested options. Without one, it is still a single message, now with a suggested default for each question.

### Removed

- `scoring.undated_penalty`: entries without a reliable date are no longer scored. (#19)

### Fixed

- A word list written as a bare string (`vetoes: gossip`) is rejected with the key name. Before, it was split into single characters, and a lone `s` or `a` vetoed or excluded almost every story. Applies to `keywords`, `impact_words`, `vetoes`, the `words` of `penalties` and `families`, and a feed's `exclude` and `url_exclude`. Penalty and family entries are validated too. (#16)
- Scripts, the YAML config and `brief --extra` files saved with a UTF-8 byte order mark (Windows Notepad and others add one) are read correctly. Before, the BOM hid the script's frontmatter, so `subtitle` and `edition` were silently lost. (#18)
- `[Sources: 1-4]` cites 1, 2, 3 and 4 (hyphen or dash). Before, it was read as 1 and 4. Anything that is not an id or a range (`[Sources: 1 and 4]`) is now an error, and a second `[Sources: ...]` line in a block adds to the first instead of replacing it. (#23)
- On Windows, `audio.provider: command` no longer crashes with `UnicodeEncodeError` when a line in a non-Latin script is sent on standard input. Text to and from every external tool (ffmpeg, edge-tts, the TTS command) is UTF-8 on every system instead of the locale code page. (#24)
- `edition.half_life_hours: 0` (or less) is a configuration error instead of a crash with a traceback in `collect`. (#26)
- `brief` and `check` without `--edition` pick the edition collected most recently, by its `generated_at`. Before, they sorted folder names, so a custom label such as `special` always won over today's date. (#26)
- `render` works when the show directory's path contains a single quote (`C:\Users\O'Brien\...`): the ffmpeg concat list escapes it. (#26)
- `enabled` and `stable_only` written as quoted strings are read as booleans: `"false"` means false. Before, any non-empty string meant true. Values other than true/false, yes/no or on/off are an error. (#26)
- `collect` refuses to replace the selection of an edition that already has `script.md` or an mp3, unless `--force` is given. Before, collecting again silently pointed the script's `[Sources: ...]` ids at other stories. (#17)
- The figure check compares units: `10%` is no longer supported by "a 10 billion deal", and `5000` no longer by "5 people". Conversions work both ways (`1,500,000` matches "1.5 million"), `percent` and `per cent` count as `%`, and numbers with several thousands separators (`1,500,000`, `1.500.000`) are parsed. (#20)
- Word count and length estimates work for Chinese and Japanese scripts: two characters count as one word. Before, a long line without spaces counted as one word, so `check` always warned that the script was far too short. Dashes and punctuation on their own no longer count as words. (#21)
- Feed entries without a reliable date are dropped instead of entering every edition with a fixed freshness. The engine tries the entry's own dates (now also ISO 8601 strings feedparser could not parse), ignoring one more than two hours in the future, then a full date in the URL. Before, undated entries were always eligible, and a future date kept full freshness until it passed. (#19)

## [0.2.0] - 2026-11-25

### Fixed

- Selection never returns more than `target_stories`. Before, every topic could fill its whole quota first, so an edition could get far more stories than asked for.
- `max_per_source` counts feeds by `id`, not by display name.
- The figure check matches whole numbers: `10%` is no longer accepted because the summary says "2010" or "10.5".
- `25 m` is no longer read as 25 million; `m`, `k` and `bn` count only when written against the number (`25m`).
- The "lines in a row" warning fires at three lines, as documented, resets at each block and is skipped for one-host shows.
- `check` validates a script against its own edition (frontmatter, then its folder) instead of the latest one.
- A script without `edition` in the frontmatter uses its folder (`data/<edition>/script.md`) instead of the file name.
- `init --update` run with the show's own copy stops with a clear message instead of crashing.
- Bad frontmatter, bad JSON and file errors print a one-line error instead of a traceback.
- A script with no blocks is reported as such.
- BBC tracking parameters (`at_medium`, `at_campaign`) are removed from links.
- An edition label must be a date or a plain slug. A frontmatter `edition: ../../x` or `--date /tmp/x` could point `data/`, `output/` and `cache/` outside the show, and `render` deletes old cache folders.

### Changed

- **Breaking:** `topic` is required for every feed and project, as the documentation already said.
- A feed's `exclude` matches whole words, like every other word list. `"ad"` no longer drops "made".
- Selection is one pass, best score first, with four limits: total, per feed, per topic and per family.
- `render` caches synthesised lines by content in `cache/tts/<edition>/`, so a second render only pays for lines that changed. Only the latest edition is kept.
- `provider: command` sends the line on standard input when the template has no `{text}`, and substitutes placeholders in one pass.
- `doctor` warns, instead of failing, when a feed does not respond (it fails only when none does), and warns about unknown keys and undeclared topics.
- `init` no longer copies `templates/` into the show; the show directory is `config/`, `scripts/`, `data/`, `output/`, `state/` and `cache/`.
- `max_age_days` for projects has no default: releases follow the edition window unless it is set lower.
- CI runs on Python 3.10 and 3.13 with ffmpeg, so the render tests run.

### Documentation

- README: the steps as a table of who reads and writes what, an architecture diagram of responsibilities, a sequence diagram of a scheduled run, and the real selection funnel of the worked example.
- Install and scheduling for Claude Code, Codex, Cursor and Gemini CLI next to Hermes.
- The worked example is a valid configuration (topics declared, English feeds for an English show).
- SKILL.md: a generic way to find the engine and scheduling for any agent. The description stays short, because skill indexes (Hermes among them) search and truncate it.
- config.md: the full `audio` table, how selection works, and working `command` examples for Linux and macOS.
- Fixed contradictions about dead feeds, `state/editions.json` and updating the engine.
- A feed with an undeclared topic is described as it behaves: weight 0.5 and no topic quota, so it competes for the global slots.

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

[Unreleased]: https://github.com/asiernoide/agentpodcast/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/asiernoide/agentpodcast/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/asiernoide/agentpodcast/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/asiernoide/agentpodcast/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/asiernoide/agentpodcast/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/asiernoide/agentpodcast/releases/tag/v0.1.0
