# Configuration reference

Two files, both YAML, both editable by hand:

```
<show>/config/show.yaml       what the show is
<show>/config/sources.yaml    what it follows
```

Anything missing gets a sensible default. Unknown keys are ignored. If a value has the wrong type, `doctor` stops with the file and the key.

## show.yaml

### `version`

Schema version. Keep it at `1`.

### `show`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `title` | string | required | Shown in the ID3 album/title and in the dossier. |
| `language` | string | `en` | Language of everything the agent writes. A BCP-47 tag or a plain name. |
| `timezone` | string | `UTC` | Informational; used by you when scheduling. |
| `target_words` | integer | `1500` | Target length of the script. About 150 words per minute. |
| `style` | string | empty | Free-form editorial brief. The best place to define tone, pacing and what to avoid. |

### `edition`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `window_hours` | number | `36` | A story older than this is not eligible. |
| `half_life_hours` | number | `18` | Hours until a story's freshness score halves. |
| `target_stories` | integer | `8` | How many stories the selector tries to include. |
| `max_per_source` | integer | `2` | Maximum slots for one feed. |

### `hosts`

One to three hosts. Each one needs:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | one word | required | Becomes the script label (`ANA:`). Letters, digits, `-` and `_` only. |
| `voice` | string | required | Provider voice id. For Edge, a `ShortName` such as `en-GB-SoniaNeural`. |
| `rate` | string | `+0%` | Edge rate, e.g. `-5%` or `+8%`. |
| `pitch` | string | `+0Hz` | Edge pitch, e.g. `-12Hz`. |
| `brief` | string | empty | One line of character notes for the writer. |

A single host is valid; delete the second block. Validation drops the alternation check when there is only one.

### `topics`

A mapping. Every feed points at one topic.

```yaml
topics:
  ai:
    weight: 1.2        # ordering and score multiplier
    quota: 3           # maximum stories from this topic per edition
    keywords: ["model", "agent", "inference"]   # score boost when present
```

A story whose topic is not declared can still be collected, but it gets a low weight and the default quota. Declare every topic you use.

### `scoring`

| Key | Default | Meaning |
|---|---|---|
| `impact_words` | empty | Words that raise a story's score (crisis, launch, layoffs...). |
| `impact_step` / `impact_cap` | `0.25` / `1.8` | Boost per hit, and its ceiling. |
| `interest_step` / `interest_cap` | `0.3` / `2.2` | Boost per keyword, and its ceiling. |
| `corroboration_step` / `corroboration_cap` | `0.15` / `1.45` | Boost when several feeds carry the same story. |
| `penalties` | empty | List of `{words: [...], factor: 0.2}`. Factors multiply. |
| `vetoes` | empty | Words that drop a story entirely. |
| `undated_penalty` | `0.5` | Score multiplier for items with no date. |
| `families` | empty | `{name, words, max}`: cap how many stories about one event enter an edition. |

Scoring is deterministic: `source weight × topic weight × freshness × keyword boost × impact boost × penalties`, then a corroboration boost when the same story appears in several feeds. The code is in `scripts/core.py`.

### `audio`

| Key | Default | Meaning |
|---|---|---|
| `provider` | `edge` | `edge` (free, no key) or `command`. |
| `command` | empty | For `command`: an argv list with `{text}`, `{voice}` and `{out}`. |
| `line_pause_ms` | `420` | Silence between two lines. |
| `block_pause_ms` | `1000` | Silence between two blocks. |
| `loudness` | `-16` | Integrated loudness target in LUFS. |
| `replacements` | empty | Text substitutions applied before synthesis. |

Example of a local provider:

```yaml
audio:
  provider: command
  command: ["say", "-v", "{voice}", "-o", "{out}", "{text}"]
```

The command must write audio to `{out}`. ffmpeg converts it afterwards, so AIFF, WAV or MP3 all work.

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

Only `id`, `url` and `topic` are required. `id` must be unique. `exclude` drops an item when the word appears in its title or summary; `url_exclude` drops it when the URL contains the fragment.

### `projects`

GitHub releases are collected from `https://github.com/<repo>/releases.atom`.

```yaml
projects:
  - id: cpython
    name: CPython
    repo: python/cpython
    topic: tech
    weight: 0.8
    stable_only: true
    max_age_days: 45
```

`stable_only: true` skips release titles containing alpha, beta, rc, nightly or snapshot. `max_age_days` is capped by the edition window.

## Adding feeds from an OPML file

There is no importer by design: an OPML file is a small XML tree, and the agent can read it and write the YAML entries. Ask the agent to convert it, then run `doctor` to confirm every URL responds.
