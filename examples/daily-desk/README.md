# The Daily Desk (example)

A complete, runnable show: two hosts, three topics, six public feeds. It uses Edge TTS, so it needs no API key.

The feeds are a demo, not a reading list. Replace them with your own before making it your show.

## Try it

From the repository root:

```bash
uv run skills/agent-podcast/scripts/agentpodcast.py init --home ~/Podcasts/daily-desk
cp examples/daily-desk/show.yaml ~/Podcasts/daily-desk/config/show.yaml
cp examples/daily-desk/sources.yaml ~/Podcasts/daily-desk/config/sources.yaml
uv run ~/Podcasts/daily-desk/scripts/agentpodcast.py doctor
uv run ~/Podcasts/daily-desk/scripts/agentpodcast.py collect
uv run ~/Podcasts/daily-desk/scripts/agentpodcast.py brief
```

Then read `~/Podcasts/daily-desk/data/<edition>/brief.md`, write the script in the same directory, and run:

```bash
uv run ~/Podcasts/daily-desk/scripts/agentpodcast.py check ~/Podcasts/daily-desk/data/<edition>/script.md
uv run ~/Podcasts/daily-desk/scripts/agentpodcast.py render ~/Podcasts/daily-desk/data/<edition>/script.md
```

The episode lands in `~/Podcasts/daily-desk/output/<edition>.mp3`, with its source list next to it.

## What to change first

- `show.title`, `show.language` and `show.target_words`.
- The hosts and their voices.
- The topics: `ai`, `gaming` and `tech` are examples; use whatever you follow.
- The sources. Six feeds is enough for a daily show; more is not automatically better.
