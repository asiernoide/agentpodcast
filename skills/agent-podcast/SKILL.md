---
name: agent-podcast
description: "Use when running a personal podcast from RSS feeds."
version: 0.1.1
author: agentpodcast contributors
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [podcast, news, rss, tts, briefing, audio]
    blueprint:
      schedule: "0 7 * * *"
      deliver: local
      prompt: "Produce today's episode of the user's Agent Podcast show following the agent-podcast skill."
---

# Agent Podcast

A local-first newsroom for one person. The engine collects feeds, scores and selects stories, writes a dossier and validates the script. You (the agent) do the editorial work: verify, write, and deliver. Nothing leaves the machine except the feed requests and whatever you send.

## When to use

- The user wants a daily, weekly or on-demand audio briefing from RSS feeds and GitHub releases.
- The user asks to set up, run, fix or change their podcast.
- An existing show needs an episode: collect, write, check, render, deliver.

## Requirements

- Python 3.10+ and `ffmpeg`/`ffprobe` on PATH.
- The engine's dependencies are declared inline: `feedparser`, `PyYAML`, `edge-tts`.
- `uv` is the easiest way to run it. If `uv` is missing, create a venv and use its interpreter instead of `uv run`:

```bash
python3 -m venv ~/.local/share/agentpodcast/venv
~/.local/share/agentpodcast/venv/bin/pip install feedparser pyyaml edge-tts
```

## Locate the engine

The scripts ship next to this SKILL.md. If your runtime exposes the skill directory (in Hermes, `skill_view` returns `skill_dir`), use it as `SKILL_DIR`. Otherwise use the path where the repository was cloned.

```bash
SKILL_DIR="<skill_dir from skill_view>"
uv run "$SKILL_DIR/scripts/agentpodcast.py" --version
```

After `init`, the show has its own copy at `<show>/scripts/agentpodcast.py`; use that one from then on.

## First run: the interview

Ask these questions in one compact message, not one by one. Adapt the wording; do not read them verbatim.

1. **Show title.**
2. **Language.** Everything written in the show uses it. The engine, the script markers and this skill stay in English.
3. **Schedule.** Timezone, preferred delivery time and cadence (daily, weekdays, weekly).
4. **Length.** Target words or minutes. 1500 words is about 10 minutes.
5. **Topics and sources.** Ask for feed URLs, or an OPML export from their RSS reader. If they have no feeds, offer to find a few for their topics with web search and confirm the list before writing it.
6. **Hosts.** One to three. Names must be one word (they become the script labels), plus a one-line character brief for each.
7. **Voices.** Edge works without a key: run `voices --locale <locale>` and offer two or three candidates per host. If they want OpenAI, ElevenLabs or Gemini, set `audio.provider` and the matching environment variable (`OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, `GEMINI_API_KEY`); the voice is the provider's name or ID.
8. **Delivery.** This chat through your own messaging tool, a folder, or both. Never assume a platform.

Then set up the show:

```bash
uv run "$SKILL_DIR/scripts/agentpodcast.py" init --home ~/Podcasts/<slug>
```

Write `config/show.yaml` and `config/sources.yaml` from the answers. Keep the comments. Do not invent feeds: use only what the user gave or confirmed. Then:

```bash
uv run <show>/scripts/agentpodcast.py doctor --home <show>
```

If `doctor` fails, fix that before producing anything. If it passes, run `collect` and `brief`, show the user the top stories, and offer a first episode.

## The daily loop

Work from the show directory. `<show>/scripts/agentpodcast.py` resolves its own home, so `--home` is optional once you are inside it.

1. **Collect.** `... collect` fetches the feeds, scores, clusters and selects. It writes `data/<edition>/selected.json` and `candidates.json`.
2. **Brief.** `... brief` writes `data/<edition>/brief.md`: the stories, their summaries, links and the script format.
3. **Write.** Read `brief.md`. Open the original links for the stories that matter and verify the facts you intend to use. Write `data/<edition>/script.md` in the show language.
4. **Check.** `... check data/<edition>/script.md`. Fix every error. Read the warnings: a figure that is not in the cited summary must be verified or removed.
5. **Render.** `... render data/<edition>/script.md`. It synthesises, masters and tags `output/<edition>.mp3`, and writes `output/<edition>-sources.md`.
6. **Deliver.** Send the mp3 with your own messaging tool, then the sources list as a separate message. If there is no gateway, leave both files in `output/` and tell the user the exact paths.

## Writing rules

- Content in the show language. Machine markers (`## 01 · Title`, `[Sources: 1, 4]`) always in English.
- Speaker labels are the host names in capitals. Alternate; do not let one host speak three times in a row.
- End every block with `[Sources: ...]`, using the ids in the brief. Use `[Sources: -]` only for blocks that cite nothing.
- Every number must be in the summary of a source cited in that block, or verified by you and attributed. No invented figures, names, quotes or dates.
- No filler, no ads, no "in today's episode we will talk about". Say the thing.
- If there is not enough material, make a shorter episode. Never pad it.
- The frontmatter needs `edition` and a short `subtitle` (2 to 6 words). It becomes the episode title.

## Scheduling

The skill carries a blueprint for a daily 07:00 run. When the user accepts it, adjust the cron expression to their timezone and preferred time. The job prompt is the blueprint prompt; the skill does the rest. Delivery is `local` because the agent sends the episode itself.

## Pitfalls

- **A dead feed does not stop the edition.** `collect` lists it under `errors` and carries on. Do not edit the config because of one transient DNS failure.
- **`edge-tts` needs network.** If synthesis fails, retry once; if it still fails, say so instead of shipping a half episode.
- **`check` warnings are not bugs.** They are the list of claims to verify.
- **No secrets in YAML.** Tokens belong in the environment; the engine has no credentials of its own.
- **Do not hand-edit `state/editions.json`.** Episode numbers are assigned by `render`.

## Reversal

Delete the show directory and the cron job. Nothing outside the show is touched.
