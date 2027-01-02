# Changelog

Notable changes to Agent Podcast. Versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- `render --dry-run` shows how many lines and characters a render would synthesise and how many are already cached, with an estimated cost if `audio.price_per_million_chars` is set. (#12)

### Fixed

- The figure check reads percent and scale words in English, Spanish, French, German, Italian and Portuguese, generated from Unicode CLDR, so `57.000 millones`, `57 Milliarden` and `57 billion` are compared as values while `billion` in the script follows the show language (10⁹ in English, 10¹² in French and German). In cited text it is always the English one, so "57 billion" translated as "57 Billionen" gives a warning. (#57)
- `audio.replacements` no longer changes parts of other words (`US` inside `USB`), and one replacement no longer alters the result of another. (#68)
- The figure check understands `trillion`, `tn`, `T` and `B`, so `$57B` is no longer compared as a plain 57. (#67)
- `render --out` rejects unsupported file extensions before synthesising speech. (#75)
- `doctor` reports more mistakes before the first episode: unknown keys inside `topics`, `penalties` and `families`, a `command` that is not installed or has no `{out}`, a `rate` or `pitch` that Edge rejects, and GitHub projects that do not respond. (#69)
- `collect` uses the order in `sources.yaml` for repeated links and tied scores, so a slower feed no longer changes the selection. (#62)
- Story filters now respect word boundaries in Cyrillic, Greek and Polish while still matching keywords alongside Chinese, Japanese, Korean and Thai text. (#65)
- `check` reports every line inside a block that would not be spoken, instead of approving the script without it. Labels in bold, in a list, with a space before the colon or with a full-width colon are read. (#60)

## [0.4.0] - 2026-12-26

### Added

- Episodes remember the stories they cited. An article an earlier episode used is not selected again, and a story or theme the last few episodes already carried scores lower, so it has to beat fresh news to get back in. When it does, the brief tells the writer it was already covered. Set with `edition.memory_days` and `edition.repeat_penalty`. (#4)
- `collect` can download the text of the selected articles, for a fuller brief and a figure check against the whole article. Off by default: `edition.fetch_articles` or `collect --fetch-articles`. (#6)
- `collect` warns when topic quotas leave the episode short of `target_stories`. (#35)
- A sample episode you can play from the README.

### Changed

- Topics have no quota by default, so one topic can fill the whole episode. (#35)
- The template pushes Black Friday, Cyber Monday and coupon stories much further down, and no longer penalises "deal" and "best", which are common in real news. Existing shows keep their own `show.yaml`.
- The license and the skill name Asier Gallego Roca as author and maintainer.

### Fixed

- The opening can say the date of the episode without a figure warning, and the agent is told not to cut good lines to reach zero warnings. (#5)
- Host names and script labels now accept letters from any alphabet and match without regard to case. (#22)
- Capitalized script labels also work for host names such as Aydın; ambiguous host labels are rejected in the configuration. (#66)
- OpenAI, ElevenLabs and Gemini are tried again after a 429, a 5xx or a dropped connection, so one busy moment no longer stops the render. (#71)
- Redirected CLI output uses UTF-8 so Unicode script text and diagnostics remain readable on Windows. (#54)
- Release candidates such as `v0.40.19-rc0` are skipped with `stable_only`, also when only the tag says so. (#33)
- Edge TTS waits between retries, so a short drop no longer stops the render. (#34)
- When every source is down, `collect` stops with an error and keeps the edition's files, instead of writing an empty selection. `--quiet` still reports failed sources on stderr. (#63)
- Google News publisher suffixes no longer make unrelated headlines look like the same story. (#47)
- Clustering compares headline words and stop words without accents, so spelling variants of the same story can be grouped. (#74)
- Entries of a changelog that share one page and differ only in the `#fragment` are kept apart, instead of all but the first being dropped. (#61)
- A penalty rule applies its factor once, however many of its words match a story, instead of once per matching word. (#64)
- Story clustering keeps at most one item from each feed, including feeds added after the first item. (#76)
- Topics without a quota follow `collect --target`, and a `--target` below 1 or an `--hours` of 0 or less is rejected. (#72)
- An interrupted render no longer leaves a cut line in the cache for the next render to reuse. (#70)
- A broken `state/editions.json` stops `collect`, `render` and `state` with an error, and `doctor` reports it, instead of restarting the episode numbers at #1. A byte order mark in the file is accepted. (#59)
- One malformed link no longer discards its whole feed, and relative links are resolved against the feed URL. (#73)
- Articles whose link has accents or spaces can be fetched, feeds sent compressed are read, and removing tracking parameters leaves the rest of the link as it was. (#73)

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

[0.4.0]: https://github.com/asiernoide/agentpodcast/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/asiernoide/agentpodcast/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/asiernoide/agentpodcast/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/asiernoide/agentpodcast/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/asiernoide/agentpodcast/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/asiernoide/agentpodcast/releases/tag/v0.1.0
