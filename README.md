<img src=".github/assets/icon.svg" width="96" alt="Agent Podcast logo">

# Agent Podcast

[![CI](https://github.com/asiernoide/agentpodcast/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/asiernoide/agentpodcast/actions/workflows/ci.yml?query=branch%3Amain)
[![Release](https://img.shields.io/github/v/release/asiernoide/agentpodcast)](https://github.com/asiernoide/agentpodcast/releases/latest)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.13-3776AB?logo=python&logoColor=white)](.github/workflows/ci.yml)
[![Platforms](https://img.shields.io/badge/platform-Linux%20%7C%20Windows-lightgrey)](.github/workflows/ci.yml)
[![Agent Skill](https://img.shields.io/badge/Agent%20Skill-SKILL.md-8A2BE2)](skills/agent-podcast/SKILL.md)
[![License](https://img.shields.io/github/license/asiernoide/agentpodcast)](LICENSE)

**Feeds in, episode out.** A local-first newsroom for your AI agent. A small deterministic engine collects the feeds you choose, selects the stories, writes a dossier and validates the script. Your agent writes the episode and delivers it; a text-to-speech engine reads it. No server, no account, and the default voice engine (Edge TTS) needs no key.

It is packaged as an [Agent Skill](skills/agent-podcast/SKILL.md): a `SKILL.md` plus plain Python scripts, so it works with Hermes, Claude Code, Codex, Cursor, Gemini CLI or any agent that can read instructions and run commands.

[![Listen to a sample episode · 2 min](https://img.shields.io/badge/%E2%96%B6%20Listen%20to%20a%20sample%20episode-2%20min-8A2BE2?style=for-the-badge&labelColor=24292f)](https://cdn.jsdelivr.net/gh/asiernoide/agentpodcast@main/.github/assets/sample-episode.mp3)

<details>
<summary>How the sample was made</summary>

Two hosts, free Edge TTS voices. Made from real tech, AI and science news, written by the agent and checked by the engine.

| | |
|---|---|
| Show | *The Morning Diff* #1 · "Icy moons and maths machines", in English |
| Agent | Claude Code with Claude Opus 5.5, which wrote the script from the brief |
| Hosts | Ada (`en-US-AvaMultilingualNeural`) and Leo (`en-US-AndrewMultilingualNeural`), Edge TTS, default rate and pitch |
| Feeds | The Verge AI, TechCrunch AI, Ars Technica, IEEE Spectrum, New Scientist |
| Topics | `ai`, `tech` and `science`, up to 3 stories each, with vetoes for politics and conflict |
| Selection | 7 stories from a 120-hour window, 5 used in the script |
| Length | Target of 320 words; the script has 312, and `check` found no errors or warnings |

</details>

## What it does

- Watches RSS/Atom feeds and GitHub releases.
- Scores, deduplicates and selects stories with fixed rules: no model call per item.
- Builds a dossier with summaries, links and the exact script format.
- Checks the script: structure, speakers, sources, length, and flags figures, quotes, names and dates that are not in the cited stories.
- Renders an mp3 with per-host voices, loudness normalisation and ID3 tags.
- Hands the files back to the agent, which delivers them with its own messaging tool.

The engine never calls a model. The only model in the loop is the agent you already use.

## How it works

```mermaid
flowchart LR
    feeds{{"Your feeds"}}
    chat{{"Your chat<br/>or a folder"}}

    subgraph engine["Engine: deterministic, no model"]
        direction TB
        collect["collect<br/>select stories"]
        brief["brief<br/>write the dossier"]
        check["check<br/>validate the script"]
        render["render<br/>voices · mp3"]
    end

    subgraph agent["Your agent: the only model"]
        direction TB
        write["verify facts<br/>write script.md"]
        deliver["deliver"]
    end

    feeds --> collect --> brief --> write --> check
    check -- "errors" --> write
    check -- "ok" --> render --> deliver --> chat
```

| # | Step | Who | Writes |
|---|------|-----|--------|
| 1 | `collect` | engine | `data/<edition>/selected.json` |
| 2 | `brief` | engine | `data/<edition>/brief.md` |
| 3 | write | agent | `data/<edition>/script.md` |
| 4 | `check` | engine | nothing: errors and warnings on screen |
| 5 | `render` | engine | `output/<edition>.mp3`, `data/<edition>/sources.md` |
| 6 | deliver | agent | your chat, a folder, or both |

Steps 3 and 4 repeat until `check` reports no errors. `render` runs the same validation and refuses a script with errors, so nothing is published unchecked. The engine and the agent only exchange data through files in the show directory; the full picture, with every file and network call, is in [Architecture](docs/architecture.md).

## Install

You need Python 3.10+, `ffmpeg` on `PATH` and, ideally, [`uv`](https://docs.astral.sh/uv/). The skill is the folder [`skills/agent-podcast/`](skills/agent-podcast/).

**Hermes:**

```bash
hermes skills install asiernoide/agentpodcast/skills/agent-podcast
```

**Claude Code, Codex, Cursor, Gemini CLI and others:** clone the repository and link the skill folder into your agent's skills directory.

```bash
git clone https://github.com/asiernoide/agentpodcast ~/src/agentpodcast
ln -s ~/src/agentpodcast/skills/agent-podcast ~/.claude/skills/agent-podcast
```

Then tell your agent: *"set up my podcast"*. It interviews you, writes the configuration, checks the feeds and offers a first episode.

Skills directories for each agent, Windows commands and running without `uv`: [Install](docs/install.md).

## Quickstart without an agent

The engine runs on its own; only the writing step needs someone (or something) to write.

```bash
uv run skills/agent-podcast/scripts/agentpodcast.py init --home ~/Podcasts/my-show
cd ~/Podcasts/my-show
$EDITOR config/show.yaml config/sources.yaml
uv run scripts/agentpodcast.py doctor
uv run scripts/agentpodcast.py collect
uv run scripts/agentpodcast.py brief
```

Write `data/<edition>/script.md` from `brief.md` (the format is in [`script-format.md`](skills/agent-podcast/references/script-format.md)), then:

```bash
uv run scripts/agentpodcast.py check data/<edition>/script.md
uv run scripts/agentpodcast.py render data/<edition>/script.md
```

The result is `output/<edition>.mp3` plus `data/<edition>/sources.md`.

## Configuration

`config/show.yaml` defines the show: language, length, hosts, voices, topics and scoring. `config/sources.yaml` holds the feeds, empty on purpose: no feed catalogue ships with the project. Add your own, or ask your agent to convert an OPML export from your RSS reader.

Voices come from Edge TTS (free, no key), OpenAI, ElevenLabs, Gemini or any local command; keys live in the environment, never in YAML.

Everything lives in the show directory. Move it, copy it or delete it; nothing outside it is touched.

## Documentation

| | |
|---|---|
| [Architecture](docs/architecture.md) | The full diagram, a scheduled run step by step, the show directory. |
| [How stories are selected](docs/selection.md) | Window, scoring, clustering and limits. |
| [Install](docs/install.md) | Every agent, Windows, running without `uv`, updating. |
| [Scheduling](docs/scheduling.md) | Daily episodes with Hermes or the system scheduler. |
| [Voices](docs/voices.md) | TTS providers and choosing a voice per host. |
| [A worked example](docs/example.md) | A real two-host show, from config to Telegram. |
| [Configuration reference](skills/agent-podcast/references/config.md) | Every key in `show.yaml` and `sources.yaml`. |
| [Troubleshooting](skills/agent-podcast/references/troubleshooting.md) | Common failures and their fixes. |
| [Contributing](docs/contributing.md) | Layout, tests, CI and conventions. |

## What it is not

- Not a podcast host or a server. It produces files; where they go is your call.
- Not a hosted service. Edge TTS is free and needs no key; ElevenLabs, OpenAI and Gemini use your own key; `audio.provider: command` wraps anything else.
- Not a feed catalogue. You decide what you read.

## Author

Created and maintained by [Asier Gallego Roca](https://github.com/asiernoide). Contributions are welcome through pull requests; every one is reviewed and merged by the maintainer, who also decides the project's direction.

Before working on an issue, comment `/take` on it and a bot assigns it to you, so nobody else starts on the same issue. How claims work: [Contributing](docs/contributing.md#working-on-an-issue).

## License

MIT, © 2026 Asier Gallego Roca. See [`LICENSE`](LICENSE). Copies and derived works must keep that copyright and license notice.
