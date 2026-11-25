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

The easiest path is to ask your agent: *"set up my podcast"* or *"configure my podcast"*. It loads the skill, asks the questions and writes the configuration. If you prefer to run the steps yourself:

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

The result is `output/<edition>.mp3` plus `data/<edition>/sources.md`.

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

A two-host daily show about gaming, AI, tech and world news, delivered to Telegram from Hermes. **The Tea** is hosted by Melina and Ranni, with English voices (`en-GB-SoniaNeural` and `en-GB-LibbyNeural`, the second slightly lower). Four feeds are enough to start.

```mermaid
flowchart LR
    subgraph feeds["Four feeds"]
        G["Gaming"]
        A["AI"]
        T["Tech"]
        W["World"]
    end
    G --> C["collect"]
    A --> C
    T --> C
    W --> C
    C --> S["score · cluster · select"]
    S --> D["brief.md"]
    D --> H["agent: verify and write"]
    H --> K{"check"}
    K -- "errors" --> H
    K -- "ok" --> R["render"]
    R --> O["episode.mp3 + sources.md"]
    O --> M["Telegram via Hermes"]
```

The shape of the two configuration files:

```yaml
# config/show.yaml
show:
  title: "The Tea"
  language: en-GB
hosts:
  - {name: Melina, voice: en-GB-SoniaNeural}
  - {name: Ranni, voice: en-GB-LibbyNeural, pitch: "-8Hz"}

# config/sources.yaml
sources:
  - {id: eurogamer_es, url: "https://www.eurogamer.es/feed", topic: gaming}
  - {id: verge_ai, url: "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", topic: ai}
  - {id: ars, url: "https://feeds.arstechnica.com/arstechnica/index", topic: tech}
  - {id: bbc_world, url: "http://feeds.bbci.co.uk/news/world/rss.xml", topic: world}
```

In Hermes, the daily job can deliver the run summary to Telegram, and the agent sends the episode as a document:

```bash
hermes cron create "0 8 * * *" --name "The Tea · daily episode" \
  --skill agent-podcast --deliver telegram \
  "Produce today's episode of The Tea. The show directory is ~/Podcasts/the-tea."

hermes send -t telegram "MEDIA:$HOME/Podcasts/the-tea/output/<edition>.mp3"
```

This is an illustration, not a bundled configuration: `init` creates the files and the skill fills them from your answers.

## Configuration

`config/show.yaml` defines the show: language, length, hosts, voices and topics. `config/sources.yaml` holds the feeds, empty on purpose. Full reference: [`skills/agent-podcast/references/config.md`](skills/agent-podcast/references/config.md).

No feed catalogue ships with the project. Add your own feeds, or ask your agent to convert an OPML export from your RSS reader.

## What it is not

- Not a podcast host or a server. It produces files; where they go is your call.
- Not a hosted service. Edge TTS is free and needs no key; ElevenLabs, OpenAI and Gemini use your own key; `audio.provider: command` wraps anything else.
- Not a feed catalog. You decide what you read.

## License

MIT. See [`LICENSE`](LICENSE).
