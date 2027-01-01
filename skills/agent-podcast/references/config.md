# Configuration reference

Two files, both YAML, both editable by hand:

```
<show>/config/show.yaml       what the show is
<show>/config/sources.yaml    what it follows
```

Anything missing gets the default below. A value of the wrong type stops every command with the key that is wrong. A key the engine does not know is ignored, and `doctor` lists it so a typo does not go unnoticed.

## show.yaml

### `version`

Schema version. Keep it at `1`.

### `show`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `title` | string | required | Album and title in the ID3 tags, and the heading of the dossier. |
| `language` | string | `en` | Language of everything the agent writes. A BCP-47 tag or a plain name. |
| `timezone` | string | `UTC` | A note for the agent when it sets the schedule. The engine names editions after the date on the machine's own clock. |
| `target_words` | integer | `1500` | Target length of the script. About 150 words per minute; in Chinese and Japanese two characters count as one word. |
| `style` | string | empty | Free-form editorial brief. The best place to define tone, pacing and what to avoid. |

### `edition`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `window` | string | `since_last` | `since_last`: stories since the last rendered episode, plus `overlap_hours`. `fixed`: always the last `window_hours`. |
| `window_hours` | number | `36` | The first episode's window, and every window in `fixed` mode. |
| `overlap_hours` | number | `12` | Extra hours before the last episode's collection, for items that reach a feed after their date. |
| `max_window_hours` | number | `168` | Longest window for one episode, after a long break. The next episode starts from this one as usual. |
| `half_life_hours` | number | half the window | Only for windows not anchored on a previous episode (the first episode, `collect --hours`, `fixed` mode): hours until a story's freshness halves. Must be greater than 0. |
| `target_stories` | integer | `8` | Maximum stories in the dossier. |
| `max_per_source` | integer | `2` | Maximum stories from one feed. |
| `memory_days` | number | `7` | How long `render` remembers the stories an episode cited (in `state/covered.json`); the last episode is always remembered. `collect` drops an article cited in that time. From `0` (memory off; the file is left as it is) to `365`. |
| `repeat_penalty` | number | `0.5` | Score multiplier for each of the last 3 episodes that carried the same story under another link, or a story of the same `scoring.families` entry. Greater than 0, at most 1; `1` turns the cool-down off. |
| `fetch_articles` | boolean | `false` | `collect` also downloads the text of the selected articles. See below. |

With the defaults, a daily show gets the same 36-hour window as before (24 h since the last episode plus 12 h of overlap) and a show every three days an 84-hour one. Inside a window anchored on the last episode, age does not affect the score: stories compete on relevance alone. `collect`, `brief` and `doctor` say which window they use and why; `collect --hours` overrides it. How it works: `docs/selection.md` in the repository.

The overlap, and ongoing stories that get a new article every day, would bring back what an episode already said. So `collect` drops an article an episode cited in the last `memory_days`, and multiplies by `repeat_penalty` the score of a story the last 3 episodes already carried under another headline, or whose family they carried. Such a story can still get in if it beats fresh ones; `brief.md` then marks it as covered so the writer only tells what is new. `collect --show-all` lists what was dropped or cooled down, and why.

Many feeds only carry a line or two. With `fetch_articles: true`, or `collect --fetch-articles` for one edition (`--no-fetch-articles` to skip it), `collect` opens the page of each **selected** story, and of up to two other articles about it, and saves the main text in `data/<edition>/articles/<id>.txt`. `brief.md` then shows the start of each article, and `check` compares figures with the whole text. It makes one request per article, gives up after 15 seconds without an answer or 30 in all, and only opens `http` and `https` links. A page that gives no text (a paywall, a site that refuses programs with a 403, a video, a link that only redirects with JavaScript, as Google News does) is listed and the story keeps its feed summary. The files stay in the show directory.

### `hosts`

One to three hosts. Each one has:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | one word | required | Becomes the script label (`JOSÉ:`, `小林:`). Use up to 24 characters, starting with a letter from any alphabet. Subsequent characters may be letters, combining marks, digits, `-` or `_`. Names and their capitalized script labels must be unique after NFC normalization and case folding (for example, Aydın and Aydin both produce AYDIN). |
| `voice` | string | required | Provider voice: an Edge `ShortName` such as `en-GB-SoniaNeural`, an OpenAI or Gemini voice name, an ElevenLabs voice ID, or whatever your `command` expects. |
| `rate` | string | `+0%` | Speaking rate, e.g. `-5%` or `+8%`. Edge uses it directly and needs the sign and a whole number; OpenAI and ElevenLabs get it as speed. |
| `pitch` | string | `+0Hz` | Edge only, e.g. `-12Hz`, also with a sign. |
| `brief` | string | empty | One line of character notes for the writer. |

A single host is valid: delete the second block. With one host, `check` does not warn about lines in a row.

### `topics`

A mapping. Every feed points at one topic.

```yaml
topics:
  ai:
    weight: 1.2        # score multiplier
    quota: 3           # optional: maximum stories from this topic per edition
    keywords: ["model", "agent", "inference"]   # score boost when present
```

`quota` defaults to `target_stories`, so one topic can fill the whole edition. Set a lower quota only to keep room for other topics: with `target_stories: 8` and topics capped at 4 and 2, an edition never has more than 6 stories. When quotas leave the selection short while candidates remain, `collect` prints a `[WARN]` naming the full topics.

A feed whose topic is not declared still works, but its stories get weight `0.5` and no topic quota: they compete for the global slots, limited only by `target_stories`, `max_per_source` and families. `doctor` warns about it. Declare every topic you use.

### `scoring`

| Key | Default | Meaning |
|---|---|---|
| `impact_words` | empty | Words that raise a story's score (crisis, launch, layoffs...). |
| `impact_step` / `impact_cap` | `0.25` / `1.8` | Boost per hit, and its ceiling. |
| `interest_step` / `interest_cap` | `0.3` / `2.2` | Boost per topic keyword, and its ceiling. |
| `corroboration_step` / `corroboration_cap` | `0.15` / `1.45` | Boost when several feeds carry the same story. |
| `penalties` | empty | List of `{words: [...], factor: 0.2}`. Factors multiply. |
| `vetoes` | empty | Words that drop a story entirely. |
| `families` | empty | `{name, words, max}`: cap how many stories about one subject enter an edition (`max` defaults to 1). |

Entries without a reliable date are dropped (see `docs/selection.md` in the repository).

Every word list (`keywords`, `impact_words`, `penalties`, `vetoes`, `families` and a feed's `exclude`) matches whole words in the title and summary, ignoring case and accents. Phrases work too: `"how to"`.
Each one must be a YAML list, even with a single entry: `vetoes: [gossip]`, not `vetoes: gossip`. `doctor` rejects a bare string.

### How stories are scored and selected

1. **Score each item:** `source weight × topic weight × freshness × keyword boost × impact boost × penalties`. Freshness is 1.0 in a window anchored on the last episode, and `0.5 ^ (age / half_life_hours)` otherwise.
2. **Cluster.** Items from different feeds with similar titles become one story, and the story's score gets the corroboration boost. The brief lists every article of a story, newest first.
3. **Select, best first.** A story is skipped if taking it would exceed `max_per_source`, its topic's `quota` or its family's `max`. Selection stops at `target_stories`.

The same config, feeds, clock and episode history always give the same selection. `collect --show-all` prints what was dropped. The code is in `scripts/core.py`.

### `audio`

| Key | Default | Meaning |
|---|---|---|
| `provider` | `edge` | `edge`, `openai`, `elevenlabs`, `gemini` or `command`. |
| `model` | per provider | Model name for the hosted providers (see below). |
| `api_key_env` | per provider | Name of the environment variable that holds the key. |
| `base_url` | per provider | API endpoint. Point `openai` at any compatible server. |
| `voice_settings` | empty | ElevenLabs only: passed through as its `voice_settings` object. |
| `command` | empty | For `command`: an argv list with `{voice}`, `{out}` and optionally `{text}`. |
| `line_pause_ms` | `420` | Silence between two lines. |
| `block_pause_ms` | `1000` | Silence between two blocks. |
| `loudness` | `-16` | Integrated loudness target in LUFS. |
| `replacements` | empty | Text substitutions applied before synthesis in one pass, longest first, for names a voice mispronounces. Entries starting or ending with a letter or digit match only on a word boundary on that side (Chinese, Japanese, Korean, Thai and other scripts written without spaces count as a boundary, and entries in them match anywhere). |
| `price_per_million_chars` | empty | What your TTS provider charges per million characters, in any currency. Only used by `render --dry-run` to estimate the cost. Leave it empty if your model bills by token or by minute. |

### TTS providers

| `provider` | API key | `voice` value | Default `model` |
|---|---|---|---|
| `edge` | none | Edge `ShortName`, e.g. `en-GB-SoniaNeural` | n/a |
| `openai` | `OPENAI_API_KEY` | `alloy`, `nova`, `onyx`, `shimmer`... | `gpt-4o-mini-tts` |
| `elevenlabs` | `ELEVENLABS_API_KEY` | voice ID from the ElevenLabs dashboard | `eleven_multilingual_v2` |
| `gemini` | `GEMINI_API_KEY` | `Kore`, `Puck`, `Charon`... | `gemini-3.8-flash-tts` |
| `command` | none | any string, passed as `{voice}` | n/a |

Keys are read from the environment at synthesis time. Never put one in `show.yaml`; `doctor` only checks that the variable exists.

- `model` overrides the provider default. Model names change; if one is retired, set the new one here.
- `api_key_env` points at a different variable name, for example `MY_OPENAI_KEY`.
- `rate` maps to OpenAI's and ElevenLabs' speed (clamped to each provider's range). Gemini has no speed control. `pitch` is Edge only.
- `voices --locale` lists Edge voices. For the other providers, copy the voice name or ID from their documentation or dashboard.

A Gemini example:

```yaml
audio:
  provider: gemini
  # GEMINI_API_KEY must be set in the environment
```

A local server that speaks the OpenAI API:

```yaml
audio:
  provider: openai
  base_url: http://localhost:8000/v1
  model: <the model name your server expects>
  api_key_env: LOCAL_TTS_KEY   # set it to any value if the server ignores keys
```

### Local engines with `command`

The command must write audio to `{out}`. ffmpeg converts whatever it writes, so WAV, AIFF or MP3 all work. If the template has no `{text}` placeholder, the line is sent on standard input instead, encoded as UTF-8 on every system, for engines that read from it.

Linux, with `espeak-ng` (voices like `en-gb` or `es`):

```yaml
audio:
  provider: command
  command: ["espeak-ng", "-v", "{voice}", "-w", "{out}", "{text}"]
```

macOS, with `say` (voices from `say -v '?'`):

```yaml
audio:
  provider: command
  command: ["say", "-v", "{voice}", "--file-format=WAVE", "--data-format=LEI16@24000", "-o", "{out}", "{text}"]
```

## sources.yaml

### `sources`

A feed is:

```yaml
sources:
  - id: example-news
    name: Example News
    url: https://example.com/feed.xml
    topic: news
    weight: 1.0
    enabled: true
    exclude: ["sponsored"]
    url_exclude: ["/deals/"]
```

`id`, `url` and `topic` are required; `id` must be unique and `topic` should be declared in `show.yaml`. `name` defaults to the id. `exclude` drops an item when one of its words appears in the title or summary (whole words, like the scoring lists). `url_exclude` drops it when the URL contains the fragment. `enabled` takes `true` or `false` (quoted `"false"`, `yes` and `no` also work; anything else is an error).

### `projects`

GitHub releases are collected from `https://github.com/<repo>/releases.atom`. `doctor` checks that it responds, as it does for a feed.

```yaml
projects:
  - id: cpython
    name: CPython
    repo: python/cpython
    topic: tech
    weight: 0.8
    stable_only: true
```

`repo` and `topic` are required. `stable_only: true` (the default) skips releases whose title or tag contains pre-release, alpha, beta, rc, nightly or snapshot, with or without a number (`rc0`, `-beta.2`). Releases follow the edition window like any feed; `max_age_days` can only make it shorter for one project.

## Adding feeds from an OPML file

There is no importer by design: an OPML file is a small XML tree, and the agent can read it and write the YAML entries. Ask the agent to convert it, then run `doctor` to confirm every URL responds.
