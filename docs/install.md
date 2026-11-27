# Install

## Requirements

- Python 3.10 or newer.
- `ffmpeg` and `ffprobe` on `PATH` (macOS: `brew install ffmpeg`; Debian/Ubuntu: `apt install ffmpeg`; Windows: `winget install Gyan.FFmpeg`).
- [`uv`](https://docs.astral.sh/uv/) is the easiest way to run the scripts: their dependencies (`feedparser`, `PyYAML`, `edge-tts`) are declared inside them, so `uv run <script>` installs them on first use.

## Installing the skill

The skill is the folder [`skills/agent-podcast/`](../skills/agent-podcast/). Install it wherever your agent looks for skills.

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
ln -s ~/src/agentpodcast/skills/agent-podcast ~/.claude/skills/agent-podcast
```

On Windows, in PowerShell (creating a symbolic link needs Developer Mode or an elevated shell; a junction does not):

```powershell
git clone https://github.com/asiernoide/agentpodcast "$HOME\src\agentpodcast"
New-Item -ItemType Junction -Path "$HOME\.claude\skills\agent-podcast" -Target "$HOME\src\agentpodcast\skills\agent-podcast"
```

| Agent | Skills directory |
|-------|------------------|
| Claude Code | `~/.claude/skills/` (personal) or `.claude/skills/` (project) |
| Codex | `.agents/skills/` |
| Cursor | `.cursor/skills/` (also reads the Claude Code and Codex folders) |
| Gemini CLI | `~/.gemini/skills/` |

These locations change between versions; if the skill is not picked up, check your agent's documentation. An agent without skill support can still use it: point it at [`SKILL.md`](../skills/agent-podcast/SKILL.md) and ask it to follow that file.

Then tell your agent: *"set up my podcast"*. It interviews you, writes the configuration, checks the feeds and offers a first episode.

## Without `uv`

Create a virtual environment once and use its interpreter wherever the docs say `uv run`.

macOS and Linux:

```bash
python3 -m venv ~/.local/share/agentpodcast/venv
~/.local/share/agentpodcast/venv/bin/pip install feedparser pyyaml edge-tts
```

`uv run X.py` becomes `~/.local/share/agentpodcast/venv/bin/python X.py`.

Windows (PowerShell):

```powershell
py -m venv "$env:LOCALAPPDATA\agentpodcast\venv"
& "$env:LOCALAPPDATA\agentpodcast\venv\Scripts\pip.exe" install feedparser pyyaml edge-tts
```

`uv run X.py` becomes `& "$env:LOCALAPPDATA\agentpodcast\venv\Scripts\python.exe" X.py`.

## Creating a show

Your agent does this during the first-run interview. By hand:

```bash
uv run skills/agent-podcast/scripts/agentpodcast.py init --home ~/Podcasts/my-show
```

`init` is the only command that runs from the repository; everything else uses the show's own copy in `<show>/scripts/`. See [Two copies of the engine](architecture.md#two-copies-of-the-engine).

## Updating

Updating the skill (`git pull` in the clone, or your agent's own update command) does not touch existing shows. Each show keeps its copy of the engine until you refresh it:

```bash
uv run skills/agent-podcast/scripts/agentpodcast.py init --home ~/Podcasts/my-show --update
```

`--update` replaces the scripts and leaves the configuration and data untouched.
