# Troubleshooting

## A feed is down

One dead feed is normal: DNS fails, a site moves, a feed returns 403, a project has a typo in its `repo`. `doctor` shows it as a warning, and `collect` records it under `errors` and carries on. Only when no feed or project responds does `doctor` fail. `collect` then stops with an error too, and leaves the files of that edition as they were: check the network and collect again. Open the URL in a browser; if it is gone, disable it (`enabled: false`) or replace it. Do not remove every source because one failed.

## `collect` says the edition already has a script

The ids in `[Sources: ...]` are positions in `data/<edition>/selected.json`, so `collect` will not replace the selection of an edition that already has `script.md` or an mp3. Keep going with the existing selection (`check`, `render`). If you really want new stories for the same date, run `collect --force` and rewrite the script from the new `brief.md`; for a separate episode, use `collect --date <label>`.

## `edge-tts` fails or produces no audio

- It needs network access to Microsoft's speech endpoint.
- Each line is tried up to four times, waiting 2, 5 and 10 seconds between attempts. If it still fails, run `render` again; the lines that already worked are reused.
- Behind a proxy that intercepts TLS, edge-tts can fail with `CERTIFICATE_VERIFY_FAILED`. It verifies against its own certificate bundle, so the fix belongs to that machine's network setup, or use another provider.
- If it keeps failing, switch `audio.provider` to `command` with a local engine, or wait.
- A very long line can time out. Split it into two lines.

## A hosted provider returns 429 or a 5xx

A busy provider (HTTP 429 or 5xx) or a dropped connection is retried up to three times, waiting 2, 5 and 10 seconds, or as long as `Retry-After` asks for. If it asks for more than a minute, or the error is another 4xx, `render` stops at once. Run it again later; the lines that already worked are reused.

## A hosted provider returns 401 or 403

`doctor` only checks that the environment variable exists. A wrong, expired or under-scoped key shows up when rendering. Put the key in the environment of the process that runs the engine, never in `show.yaml`, and try again. The engine redacts the key from error messages, but do not paste a provider error into a public issue without reading it first.

## A hosted provider returns 404 or a model error

Set `audio.model` explicitly. Model names are provider-specific and get retired. The defaults are `gpt-4o-mini-tts` for OpenAI, `eleven_multilingual_v2` for ElevenLabs and `gemini-3.8-flash-tts` for Gemini; if one stops working, check the provider's current list and override it.

## Rate and pitch do nothing with a hosted provider

`pitch` is Edge only. `rate` maps to OpenAI's and ElevenLabs' speed parameter; Gemini does not expose a speed control. Use the provider's own voice settings or style instructions when available.

## The output format is not supported

The final episode is an MP3. If you set `render --out`, use a path ending in `.mp3` (case-insensitive). Other extensions, or a missing extension, are rejected before speech synthesis starts.

## ffmpeg is missing

`render` needs `ffmpeg` and `ffprobe`:

- macOS: `brew install ffmpeg`
- Debian/Ubuntu: `sudo apt install ffmpeg`
- Windows: `winget install Gyan.FFmpeg`

`doctor` checks both binaries before an edition starts.

## `check` complains about a figure

That is the validator doing its job. The figure is not in the text of any source cited by that block. By default that text is the feed summary, often one line; with `edition.fetch_articles: true` it is the whole article, and most of these warnings go away. Open the link and verify it: keep it if it is true, and remove it only if you cannot confirm it. It is a warning, not a bug, and it does not stop the render: do not cut a good line, a joke or an aside to reach zero warnings.

## The episode number is wrong

`state/editions.json` maps editions to episode numbers, with the time each episode's stories were collected. `render` assigns a stable number per edition once and never renumbers. The next episode's window also starts from the last rendered episode, so a test render moves it too. If a test render took a number you want back, or should not count as an episode, remove that entry from the file yourself before publishing; the agent should not change it on its own. Do not put the number in the script.

If that edit leaves the file broken, `collect`, `render` and `state` stop with an error that names it, and `doctor` reports it. Nothing is overwritten, so the numbers are still there: fix the file and run the command again. The usual cause is a comma left after the last entry. Do not delete the file to get past the error, or the next episode will be #1.

## The mp3 has no title in the chat app

Chat apps read the ID3 tags, not the file name. `render` writes `title`, `artist`, `album`, `track` and `date`. If the app still shows the file name, the tags were lost in transit; send the file as a document, not as a compressed preview.

## The show has no sources

`sources.yaml` ships empty on purpose. Add feeds, or ask the agent to convert an OPML export. A show with zero enabled sources is a configuration error: `collect` refuses to run.

## Moving the show

The directory is self-contained: `config/`, `scripts/`, `data/`, `output/`, `state/`, `cache/`. Move or copy it anywhere and run `doctor` again. The `cache/` directory can be deleted at any time: it only holds the synthesised lines of the latest edition rendered, so a second render does not pay for them again.

## Updating the engine

Pull the repository (or update the skill in your agent), then run `init --update` **with the skill's copy** of the engine:

```bash
uv run <skill_dir>/scripts/agentpodcast.py init --home <show> --update
```

It refreshes `<show>/scripts/` and leaves `config/`, `data/`, `output/` and `state/` untouched. Running it with the show's own copy stops with an error, because a copy cannot update itself. Do not use `--force` for this: it also overwrites the configuration.

## `doctor` warns about an unknown key

The engine ignores keys it does not read, and `doctor` lists them. It is usually a typo (`target_story` for `target_stories`) or a key from another version. Fix or delete it.
