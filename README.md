<img src=".github/assets/icon.svg" width="96" alt="Agent Podcast logo">

# Agent Podcast

**Feeds in, episode out.** A local-first newsroom for your AI agent. A small deterministic engine collects the feeds you choose, selects the stories, writes a dossier and validates the script. Your agent writes the episode and delivers it; a text-to-speech engine reads it. No server, no account, and the default voice engine (Edge TTS) needs no key.

It is packaged as an [Agent Skill](skills/agent-podcast/SKILL.md): a `SKILL.md` plus plain Python scripts, so it works with Hermes, Claude Code, Codex, Cursor, Gemini CLI or any agent that can read instructions and run commands.

## What it does

- Watches RSS/Atom feeds and GitHub releases.
- Scores, deduplicates and selects stories with fixed rules: no model call per item.
- Builds a dossier with summaries, links and the exact script format.
- Checks the script: structure, speakers, sources, length, and flags every figure that is not in the cited summaries.
- Renders an mp3 with per-host voices, loudness normalisation and ID3 tags.
- Hands the files back to the agent, which delivers them with its own messaging tool.

The engine never calls a model. The only model in the loop is the agent you already use.

## How an episode is made

| # | Step | Who | Reads | Writes |
|---|------|-----|-------|--------|
| 1 | `collect` | engine | `config/`, the feeds | `data/<edition>/candidates.json`, `selected.json` |
| 2 | `brief` | engine | `selected.json`, `show.yaml` | `data/<edition>/brief.md` |
| 3 | write | agent | `brief.md`, the original articles | `data/<edition>/script.md` |
| 4 | `check` | engine | `script.md`, `selected.json` | nothing: errors and warnings on screen |
| 5 | `render` | engine | `script.md`, the TTS provider | `output/<edition>.mp3`, `data/<edition>/sources.md`, `state/editions.json` |
| 6 | deliver | agent | the mp3 and `sources.md` | your chat, a folder, or both |

Steps 3 and 4 repeat until `check` reports no errors. `render` refuses a script with errors, so nothing is published unchecked.

## Architecture

The agent runs the engine's commands, but the two only exchange data through files in the show directory. The engine owns selection and validation, the agent owns judgement and prose, and each one only reaches the network for its own job.

```mermaid
flowchart LR
    sched(["Schedule<br/>or you"])
    articles{{"Original<br/>articles"}}
    chat{{"Your chat<br/>Telegram, Slack..."}}

    subgraph agent["Agent: the only model"]
        direction TB
        write["Verify facts<br/>and write"]
        deliver["Deliver"]
    end

    subgraph home["Show directory"]
        direction TB
        config[("config/<br/>show.yaml<br/>sources.yaml")]
        selected[("selected.json")]
        brief_md[("brief.md")]
        script[("script.md")]
        episode[("output/EDITION.mp3<br/>sources.md")]
        ledger[("state/editions.json<br/>cache/tts/")]
    end

    subgraph engine["Engine: deterministic, no model"]
        direction TB
        collect["collect<br/>fetch · score<br/>cluster · select"]
        brief["brief"]
        check["check<br/>structure · speakers<br/>sources · figures"]
        render["render<br/>validate · TTS<br/>ffmpeg · ID3"]
    end

    feeds{{"Feeds and<br/>GitHub releases"}}
    tts{{"TTS provider<br/>Edge · OpenAI · ElevenLabs<br/>Gemini · local command"}}

    sched -->|starts| agent
    agent -.->|"runs each command"| engine
    articles -- "opened by" --- write
    chat -- "receives from" --- deliver
    write -- "reads" --- brief_md
    write -- "writes" --- script
    deliver -- "sends" --- episode
    config -- "read by" --- collect
    selected -- "written by" --- collect
    selected -- "read by" --- brief
    brief_md -- "written by" --- brief
    script -- "checked by" --- check
    script -- "read by" --- render
    episode -- "written by" --- render
    ledger -- "updated by" --- render
    collect -- "fetches" --- feeds
    render -- "calls" --- tts
```

What the diagram shows:

- **Selection is reproducible.** `collect` only depends on the config, the feeds and the clock. The same inputs give the same stories.
- **The model cannot skip the checks.** The agent only writes `script.md`; the mp3 comes out of `render`, which runs the same validation as `check` and refuses a script with errors.
- **The episode number has one owner.** `render` assigns it in `state/editions.json`; neither the agent nor the script sets it.
- **Network use is explicit.** Feeds in `collect`, the TTS provider in `render`, and whatever the agent opens to verify a story or deliver the episode.

### A scheduled run

```mermaid
sequenceDiagram
    autonumber
    participant S as Scheduler<br/>(cron, Hermes)
    participant A as Agent
    participant E as Engine
    participant W as Web
    participant T as TTS provider
    participant C as Chat

    S->>A: "Produce today's episode"
    A->>E: doctor
    E-->>A: ready (a dead feed is only a warning)
    A->>E: collect
    E->>W: fetch every enabled feed in parallel
    W-->>E: items (failures are listed, not fatal)
    E-->>A: selected.json
    A->>E: brief
    E-->>A: brief.md
    A->>W: open the links that matter
    A->>A: write script.md in the show language
    loop until no errors
        A->>E: check script.md
        E-->>A: errors and warnings
        A->>A: fix errors, verify or drop flagged figures
    end
    A->>E: render script.md
    E->>E: validate again
    E->>T: one request per new line (cached lines are reused)
    T-->>E: audio
    E-->>A: output/<edition>.mp3 + sources.md
    A->>C: the mp3, then the sources as a separate message
```

## Requirements

- Python 3.10+ and `ffmpeg`/`ffprobe` on PATH.
- [`uv`](https://docs.astral.sh/uv/) is the easiest way to run the scripts: the dependencies are declared inside them. Without `uv`, a virtualenv with `feedparser`, `PyYAML` and `edge-tts` works too (see [`SKILL.md`](skills/agent-podcast/SKILL.md#requirements)).

## Install

The skill is the folder [`skills/agent-podcast/`](skills/agent-podcast/). Install it wherever your agent looks for skills.

### Hermes

```bash
hermes skills install asiernoide/agentpodcast/skills/agent-podcast
```

Or subscribe to the repository as a tap:

```bash
hermes skills tap add asiernoide/agentpodcast
```

The skill carries a suggested daily job (a Hermes blueprint). Nothing runs until you accept it.

### Claude Code, Codex, Cursor, Gemini CLI and others

Clone the repository once and link the skill folder into your agent's skills directory, so `git pull` updates it:

```bash
git clone https://github.com/asiernoide/agentpodcast ~/src/agentpodcast
```

```bash
ln -s ~/src/agentpodcast/skills/agent-podcast ~/.claude/skills/agent-podcast
```

| Agent | Skills directory |
|-------|------------------|
| Claude Code | `~/.claude/skills/` (personal) or `.claude/skills/` (project) |
| Codex | `.agents/skills/` |
| Cursor | `.cursor/skills/` (also reads the Claude Code and Codex folders) |
| Gemini CLI | `~/.gemini/skills/` |

These locations change between versions; if the skill is not picked up, check your agent's documentation. An agent without skill support can still use it: point it at [`skills/agent-podcast/SKILL.md`](skills/agent-podcast/SKILL.md) and ask it to follow that file.

Then tell your agent: *"set up my podcast"*. It interviews you, writes the configuration, checks the feeds and offers a first episode.

## Quickstart without an agent

The engine runs on its own; only the writing step needs someone (or something) to write.

```bash
uv run skills/agent-podcast/scripts/agentpodcast.py init --home ~/Podcasts/my-show
```

```bash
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

The result is `output/<edition>.mp3` plus `data/<edition>/sources.md`. `init` is the only command that runs from the repository; everything else uses the show's own copy in `scripts/`, which finds its show by itself.

## Scheduling

A scheduled run is just your agent, started without you, with a one-line prompt. The skill does the rest.

**Hermes** has a scheduler. Accept the blueprint, or create the job yourself:

```bash
hermes cron create "0 8 * * *" --name "My show · daily episode" \
  --skill agent-podcast \
  "Produce today's episode. The show directory is ~/Podcasts/my-show."
```

**Any other agent** with a non-interactive mode works from the system scheduler (cron, launchd, systemd timers, Task Scheduler). With Claude Code and cron:

```cron
PATH=/usr/local/bin:/usr/bin:/bin:/home/me/.local/bin
0 8 * * * cd ~/Podcasts/my-show && claude -p "Produce today's episode with the agent-podcast skill. The show directory is this one." --allowedTools "Bash,Read,Write,Edit,WebFetch" >> state/cron.log 2>&1
```

The same pattern works with `codex exec "..."` or `gemini -p "..."`. Two things to know about unattended runs:

- **Permissions.** The agent must be allowed to run `uv`, edit files in the show directory and open web pages without asking. Each agent has its own flag for that; grant only what the run needs.
- **Delivery.** The agent can only deliver to places it has a tool for (a Telegram or Slack MCP server, email...). Without one, the episode stays in `output/` and the log says where.

Cron does not load your shell profile, so set `PATH` (where `uv`, `ffmpeg` and the agent live) and any TTS key in the crontab or a wrapper script.

## Voices

| `audio.provider` | Key | Notes |
|------------------|-----|-------|
| `edge` (default) | none | Free. `voices --locale en-GB` lists the voices. `rate` and `pitch` per host. |
| `openai` | `OPENAI_API_KEY` | `rate` maps to speed. `base_url` also points it at any OpenAI-compatible server, local ones included. |
| `elevenlabs` | `ELEVENLABS_API_KEY` | Voice IDs from your dashboard. `rate` maps to speed; `voice_settings` passes through. |
| `gemini` | `GEMINI_API_KEY` | Prebuilt voice names (`Kore`, `Puck`...). |
| `command` | none | Any local TTS CLI: `espeak-ng`, `say`, Piper... |

Keys live in the environment, never in YAML. Details and examples: [`config.md`](skills/agent-podcast/references/config.md#tts-providers).

## A worked example

A two-host daily show about gaming, AI, tech and world news, delivered to Telegram from Hermes. **The Tea** is hosted by Melina and Ranni with two English voices, the second slightly lower. Four feeds are enough to start.

```yaml
# config/show.yaml (only what differs from the template)
show:
  title: "The Tea"
  language: en-GB
  target_words: 1200
  style: "Two friends spilling the day's news over tea. Quick, warm, no filler."
edition:
  target_stories: 8
  max_per_source: 2
hosts:
  - {name: Melina, voice: en-GB-SoniaNeural, brief: "Calm, connects the dots."}
  - {name: Ranni, voice: en-GB-LibbyNeural, pitch: "-8Hz", brief: "Dry wit, asks why it matters."}
topics:
  world:  {weight: 1.2, quota: 3}
  ai:     {weight: 1.1, quota: 2, keywords: [model, agent, OpenAI, Anthropic, Google]}
  tech:   {weight: 1.0, quota: 2, keywords: [chip, security, launch]}
  gaming: {weight: 0.9, quota: 2, keywords: [Nintendo, PlayStation, Xbox, Steam]}
```

```yaml
# config/sources.yaml
sources:
  - {id: eurogamer, url: "https://www.eurogamer.net/feed", topic: gaming}
  - {id: verge_ai, url: "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", topic: ai}
  - {id: ars, url: "https://feeds.arstechnica.com/arstechnica/index", topic: tech}
  - {id: bbc_world, url: "https://feeds.bbci.co.uk/news/world/rss.xml", topic: world}
```

### Where the eight stories come from

This is a real `collect` run with exactly this configuration (25 November 2026, 23:00 UTC):

```mermaid
flowchart LR
    subgraph feeds["Entries in each feed"]
        direction TB
        eg["Eurogamer · 100"]
        vg["The Verge AI · 10"]
        ar["Ars Technica · 20"]
        bb["BBC World · 32"]
    end

    subgraph window["Inside the 36 h window"]
        direction TB
        eg2["gaming · 27"]
        vg2["ai · 10"]
        ar2["tech · 20"]
        bb2["world · 28"]
    end

    eg --> eg2
    vg --> vg2
    ar --> ar2
    bb --> bb2

    eg2 & vg2 & ar2 & bb2 --> items["83 usable items<br/>83 clusters: no story was<br/>covered by two feeds"]
    items --> rank["Ranked by score<br/>source × topic weight × freshness<br/>× keywords × impact × penalties"]
    rank --> cap{"Limits, best first"}
    cap -- "15 skipped:<br/>max_per_source = 2" --> skipped["dropped"]
    cap -- "8 taken" --> picked["2 world · 2 ai<br/>2 tech · 2 gaming"]
    cap -- "60 never reached:<br/>target_stories = 8" --> skipped
```

What it tells you about the configuration:

- **The feed cap decided everything.** With four feeds and `max_per_source: 2`, the edition is two stories per feed. The `world` quota of 3 never mattered, because BBC World was capped at 2 first.
- **To change the mix, change the feeds, not the weights.** A second world feed (or `max_per_source: 3`) is what lets world news take a third slot.
- **Clustering found nothing to merge,** because each feed covers a different topic. Corroboration only helps when two feeds can report the same story.

`collect --show-all` prints the dropped stories too, which is the quickest way to tune a show.

### Delivery

In Hermes, the daily job sends its run summary to Telegram, and the agent sends the episode itself as a document:

```bash
hermes cron create "0 8 * * *" --name "The Tea · daily episode" \
  --skill agent-podcast --deliver telegram \
  "Produce today's episode of The Tea. The show directory is ~/Podcasts/the-tea."
```

```bash
hermes send -t telegram "MEDIA:$HOME/Podcasts/the-tea/output/<edition>.mp3"
```

This is an illustration, not a bundled configuration: `init` creates the files and the skill fills them from your answers.

## Configuration

`config/show.yaml` defines the show: language, length, hosts, voices, topics and scoring. `config/sources.yaml` holds the feeds, empty on purpose. Full reference: [`config.md`](skills/agent-podcast/references/config.md).

No feed catalogue ships with the project. Add your own feeds, or ask your agent to convert an OPML export from your RSS reader.

The show directory holds `config/`, `scripts/`, `data/`, `output/`, `state/` and `cache/`. Move it, copy it or delete it; nothing outside it is touched.

## What it is not

- Not a podcast host or a server. It produces files; where they go is your call.
- Not a hosted service. Edge TTS is free and needs no key; ElevenLabs, OpenAI and Gemini use your own key; `audio.provider: command` wraps anything else.
- Not a feed catalogue. You decide what you read.

## License

MIT. See [`LICENSE`](LICENSE).
