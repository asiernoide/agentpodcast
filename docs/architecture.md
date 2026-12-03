# Architecture

Agent Podcast has two actors and one shared place:

- **The engine**: plain Python scripts (`agentpodcast.py`, `core.py`, `audio.py`). Deterministic, no model calls. It owns selection, validation and audio.
- **The agent**: whatever AI agent you already use (Hermes, Claude Code, Codex, Gemini CLI...). It owns judgement and prose: verifying facts, writing the script and delivering the episode. It is the only model in the loop.
- **The show directory**: where the two meet. The agent runs the engine's commands, but they only exchange data through files there.

## The full picture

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
        ledger[("state/editions.json<br/>state/covered.json<br/>cache/tts/")]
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
    ledger -- "read by" --- collect
    collect -- "fetches" --- feeds
    render -- "calls" --- tts
```

What the diagram shows:

- **Selection is reproducible.** `collect` only depends on the config, the feeds, the clock, when the last episode was collected (in `state/editions.json`), which sets the window, and what recent episodes cited (in `state/covered.json`). The same inputs give the same stories. See [How stories are selected](selection.md).
- **The model cannot skip the checks.** The agent only writes `script.md`; the mp3 comes out of `render`, which runs the same validation as `check` and refuses a script with errors.
- **The episode number has one owner.** `render` assigns it in `state/editions.json`; neither the agent nor the script sets it.
- **Network use is explicit.** Feeds in `collect`, the TTS provider in `render`, and whatever the agent opens to verify a story or deliver the episode.

## The steps of an episode

| # | Step | Who | Reads | Writes |
|---|------|-----|-------|--------|
| 1 | `collect` | engine | `config/`, the feeds, `state/editions.json` (for the window), `state/covered.json` (to avoid repeats) | `data/<edition>/candidates.json`, `selected.json` |
| 2 | `brief` | engine | `selected.json`, `show.yaml` | `data/<edition>/brief.md` |
| 3 | write | agent | `brief.md`, the original articles | `data/<edition>/script.md` |
| 4 | `check` | engine | `script.md`, `selected.json` | nothing: errors and warnings on screen |
| 5 | `render` | engine | `script.md`, the TTS provider | `output/<edition>.mp3`, `data/<edition>/sources.md`, `state/editions.json`, `state/covered.json` |
| 6 | deliver | agent | the mp3 and `sources.md` | your chat, a folder, or both |

Steps 3 and 4 repeat until `check` reports no errors. The script format is in [`script-format.md`](../skills/agent-podcast/references/script-format.md).

## A scheduled run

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

How to set one up: [Scheduling](scheduling.md).

## The show directory

`init` creates it from the templates in the skill:

| Folder | Contents | Written by |
|---|---|---|
| `config/` | `show.yaml` and `sources.yaml` | you or the agent |
| `scripts/` | the show's own copy of the engine | `init` (refreshed with `init --update`) |
| `data/<edition>/` | `candidates.json`, `selected.json`, `brief.md`, `script.md`, `sources.md` | `collect`, `brief`, the agent, `render` |
| `output/` | one mp3 per edition | `render` |
| `state/` | `editions.json`: each episode's number and when its stories were collected; `collect` reads it to set the window. `covered.json`: the stories each recent episode cited; `collect` reads it so they are not repeated | `render` |
| `cache/tts/<edition>/` | synthesised lines, reused by a second render of the same edition | `render` |

Nothing outside the show directory is touched. Move it, copy it or delete it.

## Two copies of the engine

- **The skill's copy** in `skills/agent-podcast/scripts/` is only used for `init`, which creates a show and copies the engine into it.
- **The show's copy** in `<show>/scripts/` is used for everything else. It finds its show by itself (its parent folder), so `--home` is not needed.

Updating the skill does not change existing shows until you run `init --home <show> --update` from the skill's copy. That keeps a scheduled show stable while the skill changes.
