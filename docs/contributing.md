# Contributing

Bug reports and feature requests are welcome through the [issue templates](https://github.com/asiernoide/agentpodcast/issues/new/choose). Never paste API keys, tokens or private feed URLs.

## Maintainer and pull requests

Agent Podcast is created and maintained by Asier Gallego Roca, who sets the project's direction. Pull requests from anyone are welcome; each one is reviewed and merged by the maintainer, and there are no other committers.

By opening a pull request you agree that your contribution is licensed under the project's [MIT license](../LICENSE). You keep the copyright of your changes, and your authorship stays in the git history.

## Writing issues

Descriptive and concrete, but as short as possible:

- **Title:** the problem or the change in one line (`[Sources: 1-4] is read as sources 1 and 4`).
- **Problem:** what happens and why it matters, in a few sentences.
- **Example:** the smallest config, script or command that shows it, with what you got and what you expected.
- **Done when:** the behaviour that must change, and anything that must not.

Leave out background, alternatives and design detail unless the issue is about them. One problem per issue; link related ones (`#4`) instead of repeating them.

Set the issue type: **Bug** for something that does not work as documented, **Feature** for new behaviour, **Task** for docs, CI or test work. The templates set it for you.

## Repository layout

```
skills/agent-podcast/       the skill: everything that ships to the agent
  SKILL.md                  instructions the agent follows
  LICENSE                   copy of the root LICENSE, so it ships with the skill
  scripts/agentpodcast.py   command line (init, doctor, collect, brief, check, render, voices, state)
  scripts/core.py           config, feeds, scoring, clustering, selection, brief, script checks
  scripts/audio.py          TTS providers, ffmpeg assembly, tags
  references/               documentation the agent reads while working
  templates/                show.yaml and sources.yaml copied by init
docs/                       documentation for people
tests/                      pytest suite
```

## Principles

Changes are easiest to accept when they keep these:

- **The engine never calls a model.** Selection and validation stay deterministic: the same config, feeds, clock and episode history give the same result. Judgement and prose belong to the agent.
- **Local first.** No server, no account. The only network calls are the feeds, the TTS provider and whatever the agent opens.
- **No secrets in files.** Keys are read from the environment; the engine has no credentials of its own.
- **Few dependencies.** `feedparser`, `PyYAML` and `edge-tts`, declared inline in `agentpodcast.py` so `uv run` works without a project file.
- **English machinery.** Code, markers, messages and docs are in English; the show itself can be in any language.

## Running the tests

With `uv`:

```bash
uv run --with pytest --with feedparser --with pyyaml pytest -q
```

Or in a virtual environment with `feedparser`, `pyyaml` and `pytest` installed:

```bash
pytest -q
```

Tests use fixtures and never touch the network. The audio tests need `ffmpeg` on `PATH`.

CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) compiles the scripts and runs the suite on Linux and Windows, each with the oldest and newest supported Python versions.

## Documentation

- What the agent needs to operate (config keys, the script format, troubleshooting) goes in `skills/agent-podcast/references/`, because it ships with the skill.
- Explanations, rationale and guides for people go in `docs/`, linking to `references/` instead of copying its tables.
- The README stays short: what the project is, how it works at a glance, and links here.
- A change in behaviour updates the docs in the same pull request, and gets a short, plain line in [`CHANGELOG.md`](../CHANGELOG.md) under the next version, which the maintainer sets at release time.
