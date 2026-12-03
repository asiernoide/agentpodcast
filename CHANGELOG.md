# Changelog

Notable changes to Agent Podcast. Versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

### Fixed

- Google News publisher suffixes no longer make unrelated headlines look like the same story. (#47)

## [0.3.0] - 2026-11-28

### Added

- Guides in `docs/`: architecture, story selection, install, scheduling, voices, a worked example and contributing.
- Issue templates for bug reports and feature requests.
- Tests also run on Windows.

### Changed

- Each episode covers the news since the previous one, so any schedule works without extra settings: daily, every few days or weekly. (#27)
- Within that period, the most important stories win, however old they are. (#27)
- The brief lists every article behind a story, not only the headline.
- A shorter README, with the details moved to `docs/`.
- The first-run setup asks its questions in short rounds with suggested answers.

### Removed

- `scoring.undated_penalty`: stories without a reliable date are now skipped. (#19)

### Fixed

- Stories without a date, or dated in the future, no longer slip into every episode. (#19)
- Running `collect` again no longer breaks the sources of an episode that already has a script. (#17)
- The figure check understands units and written-out numbers such as "1.5 million". (#20)
- Chinese and Japanese scripts are measured correctly, and non-Latin text works on Windows. (#21, #24)
- Files saved with Windows Notepad are read correctly. (#18)
- Source ranges such as `[Sources: 1-4]`, single-word lists and several small crashes. (#16, #23, #26)

## [0.2.0] - 2026-11-25

### Changed

- **Breaking:** every feed needs a `topic`.
- Story selection is simpler and never picks more than `target_stories`.
- Rendering again only synthesises the lines that changed.
- `doctor` warns instead of failing when only some feeds are down.
- Install and scheduling guides for Claude Code, Codex, Cursor and Gemini CLI, besides Hermes.

### Fixed

- Several fixes to the figure check, script validation and story selection.
- An edition name can no longer point outside the show folder.

## [0.1.2] - 2026-11-25

### Changed

- A use-case illustration in the README, and a corrected path in the docs.

## [0.1.1] - 2026-11-25

### Added

- ElevenLabs, OpenAI and Gemini voices. Keys are read from the environment, never from the config.
- A worked example with public feeds.

## [0.1.0] - 2026-11-25

### Added

- First release: set up a show, check it, collect feeds, write the brief, check the script and render the episode with Edge TTS or your own voice command.
- Works as a skill for Hermes or any agent that can read instructions and run commands.

[0.3.0]: https://github.com/asiernoide/agentpodcast/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/asiernoide/agentpodcast/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/asiernoide/agentpodcast/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/asiernoide/agentpodcast/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/asiernoide/agentpodcast/releases/tag/v0.1.0
