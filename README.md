# Agent Podcast

**Feeds in, episode out.** A local-first newsroom for your AI agent: it collects the feeds you choose, selects the stories, writes a dossier and validates the script. Your agent writes the episode; a text-to-speech engine reads it. No server, no account, no API keys.

## What it does

- Watches RSS/Atom feeds and GitHub releases.
- Scores, deduplicates and selects stories with deterministic rules: no model call per item.
- Builds a dossier with summaries, links and the exact script format.
- Checks the script: structure, speakers, sources, length and every figure against the cited text.
- Renders an mp3 with per-host voices, loudness normalisation and ID3 tags.
- Hands the files back to the agent, which delivers them with its own messaging tool.

The engine never calls a model. The only model in the loop is the agent you already use.

## Requirements

- Python 3.10+ and `ffmpeg`/`ffprobe` on PATH.
- `uv` is the easiest way to run the scripts; a plain virtualenv with `feedparser`, `PyYAML` and `edge-tts` works too.

## Install

### Hermes

```bash
hermes skills install asiernoide/agentpodcast/skills/agent-podcast
```

Then tell your agent: *"set up my podcast"*. It interviews you, writes the configuration, checks the feeds and offers a first episode. Installing the skill also adds a suggested daily cron job; nothing runs until you accept it.

If you prefer to subscribe to the repository as a tap:

```bash
hermes skills tap add asiernoide/agentpodcast
```

### Other agents

```bash
git clone https://github.com/asiernoide/agentpodcast
```

Point the agent at [`skills/agent-podcast/SKILL.md`](skills/agent-podcast/SKILL.md). That file is the whole protocol. The scripts are plain Python and run with `uv run` or a virtualenv.

## Quickstart

The skill drives this. If you want to do it by hand:

```bash
uv run skills/agent-podcast/scripts/agentpodcast.py init --home ~/Podcasts/my-show
$EDITOR ~/Podcasts/my-show/config/show.yaml
$EDITOR ~/Podcasts/my-show/config/sources.yaml
uv run ~/Podcasts/my-show/scripts/agentpodcast.py doctor
uv run ~/Podcasts/my-show/scripts/agentpodcast.py collect
uv run ~/Podcasts/my-show/scripts/agentpodcast.py brief
# write data/<edition>/script.md
uv run ~/Podcasts/my-show/scripts/agentpodcast.py check data/<edition>/script.md
uv run ~/Podcasts/my-show/scripts/agentpodcast.py render data/<edition>/script.md
```

The result is `output/<edition>.mp3` plus `output/<edition>-sources.md`.

## Architecture

```
feeds ──► collect ──► score ──► cluster ──► select ──► selected.json
                                                         │
                                                         ▼
                                                     brief.md
                                                         │
                                              agent: verify + write
                                                         ▼
                                                     script.md
                                                         │
                                                   check ──► render
                                                         │
                                              mp3 + sources.md
```

Three rules keep it small and predictable:

1. **The engine is deterministic.** Scoring, selection and validation are pure Python; the same inputs give the same selection.
2. **The agent does the writing.** It gets a clean dossier, not a raw feed dump.
3. **Nothing is published unchecked.** A script with structural errors cannot be rendered.

Everything lives in one directory: `config/`, `scripts/`, `data/`, `output/`, `state/`, `cache/`. Move it, copy it, delete it; nothing outside is touched.

## Configuration

`config/show.yaml` defines the show: language, length, hosts, voices and topics. `config/sources.yaml` holds the feeds, empty on purpose. Full reference: [`skills/agent-podcast/references/config.md`](skills/agent-podcast/references/config.md).

No sources ship with the project. Add your own feed URLs, or ask your agent to convert an OPML export from your RSS reader.

## What it is not

- Not a podcast host or a server. It produces files; where they go is your call.
- Not a paid service. Edge TTS is free; `audio.provider: command` lets you use any local engine.
- Not a feed catalog. You decide what you read.

## License

MIT. See [`LICENSE`](LICENSE).
