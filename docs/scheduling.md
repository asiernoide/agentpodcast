# Scheduling

A scheduled run is just your agent, started without you, with a one-line prompt. The skill does the rest: it follows the episode loop, does not ask questions (nobody is there to answer), and stops and reports if something blocks the run.

Write the schedule in your timezone, or convert it if the scheduler runs in UTC. Editions are named after the date on the machine's clock.

## Hermes

Hermes has its own scheduler. Accept the blueprint the skill carries (a daily 07:00 run), adjusting the time to yours, or create the job yourself:

```bash
hermes cron create "0 8 * * *" --name "My show · daily episode" \
  --skill agent-podcast \
  "Produce today's episode. The show directory is ~/Podcasts/my-show."
```

`--deliver` decides where the run summary goes. The agent always sends the episode itself.

## Any other agent

Any agent with a non-interactive mode works from the system scheduler: cron, launchd, systemd timers or Windows Task Scheduler. With Claude Code and cron:

```cron
PATH=/usr/local/bin:/usr/bin:/bin:/home/me/.local/bin
0 8 * * * cd ~/Podcasts/my-show && claude -p "Produce today's episode with the agent-podcast skill. The show directory is this one." --allowedTools "Bash,Read,Write,Edit,WebFetch" >> state/cron.log 2>&1
```

The same pattern works with `codex exec "..."` or `gemini -p "..."`.

## What an unattended run needs

- **`PATH`.** Cron does not load your shell profile. Set `PATH` to include `uv`, `ffmpeg` and the agent, in the crontab or a wrapper script.
- **Keys.** Any TTS key (`OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, `GEMINI_API_KEY`) must be in the job's environment, not in the YAML.
- **Permissions.** The agent must be allowed to run `uv`, edit files in the show directory and open web pages without asking. Each agent has its own flag for that; grant only what the run needs.
- **Delivery.** The agent can only deliver to places it has a tool for (a Telegram or Slack MCP server, email...). Without one, the episode stays in `output/` and the log says where.

## Cadence

Daily, weekdays and weekly all work. Today the freshness window is a fixed `edition.window_hours` (36 by default), which fits a daily show; with a longer cadence, raise it so the window covers the time since the previous episode. See [How stories are selected](selection.md) and [issue #27](https://github.com/asiernoide/agentpodcast/issues/27), which proposes deriving it from the last episode automatically.
