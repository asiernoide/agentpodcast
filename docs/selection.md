# How stories are selected

`collect` turns every enabled feed into a short list of stories for the dossier. It uses fixed rules and no model, so the same configuration, feeds and clock always give the same selection. The keys mentioned here are documented in [`config.md`](../skills/agent-podcast/references/config.md); the code is in `scripts/core.py`.

```mermaid
flowchart LR
    last["Last episode<br/>state/editions.json"] --> window["Window<br/>since the last episode"]
    window --> filter
    feeds["Every enabled feed<br/>and GitHub project"] --> filter["Filters<br/>window · exclude<br/>url_exclude · vetoes"]
    filter --> score["Score each item"]
    score --> cluster["Cluster similar<br/>headlines"]
    cluster --> select["Select, best first<br/>within the limits"]
    select --> out["selected.json"]
```

## 0. The window

Each episode covers the time since the previous one, so the window follows the show's cadence without any setting:

```
window = time since the last rendered episode was collected + overlap_hours (12)
```

- **Daily:** 24 h + 12 h = 36 h. **Every three days:** 84 h. **Weekdays:** Monday's episode covers the weekend.
- **The overlap** catches items whose feed date is earlier than the moment they appeared in the feed. It also lets in some stories the previous episode already saw; [issue #4](https://github.com/asiernoide/agentpodcast/issues/4) will remember covered stories so they are not repeated.
- **Only rendered episodes count.** A test `collect` does not move the next window. The time comes from `state/editions.json`, which `render` updates.
- **First episode:** `window_hours` (36).
- **After a long break**, one episode never reaches further back than `max_window_hours` (168, a week): older news is no longer current. The next episode starts from that one as usual. When a person is there, the agent asks before collecting a capped episode (`doctor` warns about it); a scheduled run goes ahead and says so.
- **Overrides:** `collect --hours 48` for one run, or `edition.window: fixed` to always use the last `window_hours`, as in version 0.2.

`collect` prints the window and the reason, `selected.json` records it (`window`), and `brief.md` tells the writer which period the stories cover.

## 1. Filters

An item is dropped before scoring when:

- it was published before the window starts;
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
| freshness | 1.0 until `fresh_hours` (48), then `0.5 ^ ((age - fresh_hours) / half_life_hours)`, with half the window as the half-life |
| keyword boost | `+interest_step` per topic keyword found, up to `interest_cap` |
| impact boost | `+impact_step` per `impact_words` entry found, up to `impact_cap` |
| penalties | each matching `penalties` rule multiplies by its `factor` |

### Why freshness has a plateau

Without it, a story from midnight would always lose to one from 7 a.m. the same morning, only for being a few hours older. That is not a news judgement. So every story younger than `fresh_hours` keeps full freshness and competes on relevance alone. The plateau must stay above one or two days for that to hold; with the defaults it covers the whole window of a daily show.

Past the plateau, freshness halves every `half_life_hours`, which defaults to half the window, so a longer window does not bury its first days:

| Cadence | Window | Half-life | Freshness of the oldest story |
|---|---|---|---|
| Daily | 36 h | 18 h | 1.0 (all inside the plateau) |
| Every three days | 84 h | 42 h | 0.55 |
| Weekly (capped) | 168 h | 84 h | 0.37 |

Setting `fresh_hours` or `half_life_hours` in `show.yaml` replaces these defaults. In `fixed` mode the defaults are the old ones: no plateau and a half-life of 18 hours.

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

[Issue #4](https://github.com/asiernoide/agentpodcast/issues/4) proposes remembering covered stories across episodes, so the overlap and ongoing stories do not bring back what the last episode already said. This page will describe it once it ships.
