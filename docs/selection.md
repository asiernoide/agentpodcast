# How stories are selected

`collect` turns every enabled feed into a short list of stories for the dossier. It uses fixed rules and no model, so the same configuration, feeds and clock always give the same selection. The keys mentioned here are documented in [`config.md`](../skills/agent-podcast/references/config.md); the code is in `scripts/core.py`.

```mermaid
flowchart LR
    feeds["Every enabled feed<br/>and GitHub project"] --> filter["Filters<br/>window · exclude<br/>url_exclude · vetoes"]
    filter --> score["Score each item"]
    score --> cluster["Cluster similar<br/>headlines"]
    cluster --> select["Select, best first<br/>within the limits"]
    select --> out["selected.json"]
```

## 1. Filters

An item is dropped before scoring when:

- it is older than `edition.window_hours` (36 by default), counted back from the moment `collect` runs;
- it has no reliable date. The engine uses the entry's own date (published, updated or created, in RFC 822 or ISO 8601), unless it is more than two hours in the future, which points to a wrong clock or an event listing. Failing that, it uses a full date in the URL (`/2026/11/27/` or `/2026-11-27/`), taken as midday UTC. An entry with neither is dropped, so an old story without a date cannot reappear in every edition. Mainstream feeds almost always date their entries: Atom requires it, and in a sample of 27 news and tech feeds every entry had a date;
- its title or summary contains one of the feed's `exclude` words, or its URL contains one of its `url_exclude` fragments;
- it contains one of the `scoring.vetoes` words;
- another item already has the same URL (tracking parameters such as `utm_*` are removed first).

GitHub releases only look at the five most recent entries, skip pre-releases unless `stable_only: false`, and can use a shorter `max_age_days`.

All word lists match whole words, ignoring case and accents. Phrases work too (`"how to"`).

## 2. Score

```
score = source weight × topic weight × freshness × keyword boost × impact boost × penalties
```

| Factor | Where it comes from |
|---|---|
| source weight | the feed's `weight` (default 1.0) |
| topic weight | the topic's `weight` in `show.yaml` (0.5 for an undeclared topic) |
| freshness | `0.5 ^ (age / half_life_hours)`: 1.0 for a story published now, 0.5 after `half_life_hours` (18 by default) |
| keyword boost | `+interest_step` per topic keyword found, up to `interest_cap` |
| impact boost | `+impact_step` per `impact_words` entry found, up to `impact_cap` |
| penalties | each matching `penalties` rule multiplies by its `factor` |

With the defaults, freshness is about 0.79 at 6 hours, 0.40 at 24 hours and 0.25 at 36 hours, so within a daily window a newer story wins over an older one of the same relevance.

## 3. Cluster

Items from different feeds whose headlines share enough words become one story. The story keeps the best-scored headline and link, lists the other sources as "also covered by", and gets a corroboration boost of `corroboration_step` per extra source, up to `corroboration_cap`.

Clustering only helps when two feeds can report the same story. Feeds that each cover a different topic rarely merge anything.

## 4. Select

Stories are taken best score first. A story is skipped when taking it would exceed one of these limits:

- `edition.max_per_source` stories from the same feed;
- the topic's `quota`;
- the `max` of a `scoring.families` entry it matches.

Selection stops at `edition.target_stories`. Topic weight is already part of the score, so there is no separate pass per topic.

## Tuning a show

- `collect --show-all` prints the dropped stories with their scores: the quickest way to see why something did not make it.
- With few feeds, `max_per_source` usually decides everything. To change the mix, add feeds rather than adjusting weights. [The worked example](example.md) shows this with a real run.
- A topic used by a feed but not declared in `show.yaml` gets weight 0.5 and no quota; `doctor` warns about it.

## Planned changes

The fixed 36-hour window suits a daily show but loses stories with any longer cadence. [Issue #27](https://github.com/asiernoide/agentpodcast/issues/27) proposes counting from the last episode instead, with freshness relative to that window; [issue #4](https://github.com/asiernoide/agentpodcast/issues/4) proposes remembering covered stories across episodes. This page will describe them once they ship.
