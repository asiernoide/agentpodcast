# Agent Podcast

**Feeds in, episode out.** A local-first newsroom for your AI agent: it collects the feeds you choose, selects the stories, writes a dossier and validates the script. Your agent writes the episode; a text-to-speech engine reads it. No server, no account, and Edge TTS works without a key.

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

```mermaid
flowchart LR
    F["Feeds"] --> C["collect"]
    C --> S["score · cluster · select"]
    S --> D["brief.md"]
    D --> A["Agent: verify and write"]
    A --> K{"check"}
    K -- "errors" --> A
    K -- "ok" --> R["render"]
    R --> O["episode.mp3 + sources.md"]
    O --> M["Agent messaging tool"]
```

Three rules keep it small and predictable:

1. **The engine is deterministic.** Scoring, selection and validation are pure Python; the same inputs give the same selection.
2. **The agent does the writing.** It gets a clean dossier, not a raw feed dump.
3. **Nothing is published unchecked.** A script with structural errors cannot be rendered.

Everything lives in one directory: `config/`, `scripts/`, `data/`, `output/`, `state/`, `cache/`. Move it, copy it, delete it; nothing outside is touched.

## Voices

Edge TTS is the default: free, no key, and `voices --locale` lists what it can speak.

For a different sound, set `audio.provider` to `openai`, `elevenlabs` or `gemini` and put the key in the matching environment variable (`OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, `GEMINI_API_KEY`). `rate` maps to their speed control where they have one; `pitch` is Edge only. Keys never live in YAML.

Anything else can be wrapped with `provider: command`, which runs any TTS CLI you already have.

## A worked example

[`examples/daily-desk/`](examples/daily-desk/) is a complete two-host show: six public feeds across AI, gaming and tech, a 36-hour window and Edge voices.

```mermaid
flowchart LR
    subgraph feeds["Six example feeds"]
        AI["AI · 2 feeds"]
        G["Gaming · 2 feeds"]
        T["Tech · 2 feeds"]
    end
    AI --> C["collect"]
    G --> C
    T --> C
    C --> S["score · cluster · select"]
    S --> D["brief.md"]
    D --> A["agent: verify and write"]
    A --> K{"check"}
    K -- "errors" --> A
    K -- "ok" --> R["render"]
    R --> O["episode.mp3 + sources.md"]
    O --> M["agent sends it"]
```

The core of the configuration:

```yaml
show:
  title: "The Daily Desk"
  language: en
  target_words: 1500
hosts:
  - name: Ana
    voice: en-GB-SoniaNeural
  - name: Bo
    voice: en-US-GuyNeural
topics:
  ai:     {weight: 1.2, quota: 3, keywords: [model, agent, inference]}
  gaming: {weight: 0.8, quota: 3, keywords: [steam, console, release]}
  tech:   {weight: 0.7, quota: 2, keywords: [security, chip, open source]}
```

The six feeds are a demo, not a reading list. The project ships no catalog: replace them with your own, or ask your agent to convert an OPML export.

## Configuration

`config/show.yaml` defines the show: language, length, hosts, voices and topics. `config/sources.yaml` holds the feeds, empty on purpose. Full reference: [`skills/agent-podcast/references/config.md`](skills/agent-podcast/references/config.md).

No sources ship with the project. Add your own feed URLs, or ask your agent to convert an OPML export from your RSS reader.

## What it is not

- Not a podcast host or a server. It produces files; where they go is your call.
- Not a hosted service. Edge TTS is free and needs no key; ElevenLabs, OpenAI and Gemini use your own key; `audio.provider: command` wraps anything else.
- Not a feed catalog. You decide what you read.

## License

MIT. See [`LICENSE`](LICENSE).
