# Documentation

Guides and explanations for people using or changing Agent Podcast. The project [README](../README.md) is the short version; these pages hold the details.

| Page | What it covers |
|---|---|
| [Architecture](architecture.md) | How the agent, the engine and the show directory fit together, and what a scheduled run looks like. |
| [How stories are selected](selection.md) | The freshness window, scoring, clustering and the limits that decide which stories reach the dossier. |
| [Install](install.md) | Requirements, installing the skill in each agent, and running without `uv`. |
| [Scheduling](scheduling.md) | Unattended runs with Hermes or the system scheduler. |
| [Voices](voices.md) | Choosing a TTS provider and a voice per host. |
| [A worked example](example.md) | A complete two-host show, a real `collect` run and delivery to Telegram. |
| [Contributing](contributing.md) | Repository layout, tests, CI and the conventions changes are expected to follow. |

## Reference pages inside the skill

Some documentation lives in [`skills/agent-podcast/references/`](../skills/agent-podcast/references/) instead, because it ships with the skill and the agent reads it while working:

- [`config.md`](../skills/agent-podcast/references/config.md): every key in `show.yaml` and `sources.yaml`.
- [`script-format.md`](../skills/agent-podcast/references/script-format.md): the script format and what `check` verifies.
- [`troubleshooting.md`](../skills/agent-podcast/references/troubleshooting.md): common failures and their fixes.

The rule of thumb: what the agent needs to operate goes in `references/`; explanations, rationale and guides for people go here, linking to `references/` instead of copying its tables.
