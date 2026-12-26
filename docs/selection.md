# How stories are selected

`collect` turns every enabled feed into a short list of stories for the dossier. It uses fixed rules and no model, so the same configuration, feeds, clock and episode history always give the same selection. The keys mentioned here are documented in [`config.md`](../skills/agent-podcast/references/config.md); the code is in `scripts/core.py`.

```mermaid
flowchart LR
    last["Last episode<br/>state/editions.json"] --> window["Window<br/>since the last episode"]
    window --> filter
    feeds["Every enabled feed<br/>and GitHub project"] --> filter["Filters<br/>window · exclude<br/>url_exclude · vetoes"]
    filter --> score["Score each item"]
    covered["Recent episodes<br/>state/covered.json"] --> drop & cool
    score --> drop["Drop articles<br/>already cited"]
    drop --> cluster["Cluster similar<br/>headlines"]
    cluster --> cool["Cool down stories<br/>already covered"]
    cool --> select["Select, best first<br/>within the limits"]
    select --> out["selected.json"]
```

## 0. The window

Each episode covers the time since the previous one, so the window follows the show's cadence without any setting:

```
window = time since the last rendered episode was collected + overlap_hours (12)
```

- **Daily:** 24 h + 12 h = 36 h. **Every three days:** 84 h. **Weekdays:** Monday's episode covers the weekend.
- **The overlap** catches items whose feed date is earlier than the moment they appeared in the feed. It also lets in some stories the previous episode already saw; the [memory of covered stories](#5-memory-of-covered-stories) keeps them from being repeated.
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
- another item already has the same URL. Tracking parameters such as `utm_*` and the `#fragment` are removed first. The fragment stays when a feed has several entries on one page that differ in it and in their title, as changelogs do.

Downloads run in parallel. `collect` reads the results in the order listed in `sources.yaml`, first `sources` and then `projects`. When several entries have the same URL, the first one keeps the story, even if a later source has a higher weight. This order also breaks score ties.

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
| freshness | 1.0 when the window is anchored on the last episode; otherwise `0.5 ^ (age / half_life_hours)`: see below |
| keyword boost | `+interest_step` per topic keyword found, up to `interest_cap` |
| impact boost | `+impact_step` per `impact_words` entry found, up to `impact_cap` |
| penalties | each matching `penalties` rule multiplies by its `factor` |

### How freshness works

It depends on whether the window is anchored on the previous episode.

**Recurring episodes: age does not count.** A window that starts at the last episode already holds exactly the news since then, and nothing older. Inside it, an episode should carry the most important stories of the period, not the latest ones: a story from Monday is not worse than one from Wednesday because it is older, and a story from midnight should not lose to one from 7 a.m. So every story in an anchored window has freshness 1.0, and topic, keywords, impact words and sources decide. This holds for any cadence, and for an episode capped after a long break.

**Episodes that are not anchored: newer first.** The first episode of a show, a run with `collect --hours`, and every run in `fixed` mode use an arbitrary span counted back from now. There, a newer story is worth more:

```
freshness = 0.5 ^ (age / half_life_hours)
```

`half_life_hours` defaults to half the window: 18 hours for the usual 36, so a story from 6 hours ago keeps 0.79, one from 18 hours 0.5 and one from 36 hours 0.25. Setting it in `show.yaml` changes the rate for these episodes only; anchored episodes ignore it.

Where recency matters inside an anchored window is within one story, not between stories: see the next section.

## 3. Cluster

Items from different feeds whose headlines share enough words become one story. Concretely, two headlines join when at least 55% of their significant words are shared (Jaccard similarity, ignoring case, accents and common glue words in several languages), and only across feeds: two items from the same feed are never merged. Accents are removed from comparison tokens and stop words, not from the displayed headline: for example, `Pokémon` and `Pokemon` match. The story gets a corroboration boost of `corroboration_step` per extra source, up to `corroboration_cap`.

A story can contain at most one item from each feed. If a matching story already contains an item from that feed, the new item must join another story or start its own.

The story keeps its best-scored headline, link and summary. The other articles may carry a later update or another angle, so `brief.md` lists all of them under the story, newest first, with their date, link and summary, and says which one is newest when it is not the headline. The writer decides what to use, after checking that the newest article is about the same thing. The figure check in `check` accepts a figure found in any of the story's articles, since the writer sees them all.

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
- A story that keeps coming back scores lower for a few episodes: `--show-all` says `cooling down` and why. Lower `repeat_penalty` to make that stronger, or set it to `1` to turn it off.

## 5. Memory of covered stories

The overlap, and an ongoing story that gets a new article every day (a trial, a product cycle, an election), would bring back what the last episode already said. So the engine remembers what each episode cited.

- **What is remembered.** `render` writes `state/covered.json`: for each story the script cites, its headline, topic, family, source, the earlier episodes that already carried it, and every article clustered into it (link, headline, summary and source). Stories the brief offered but the script did not cite are not remembered. Episodes older than `edition.memory_days` (7) are forgotten, except the last one: a weekly show whose next run starts a few minutes late still remembers it. With `memory_days: 0` nothing is read or written, and the file is left as it was.
- **The same article is dropped.** Before clustering, `collect` drops any item whose link (after removing tracking parameters) an episode cited in the last `memory_days`.
- **The same story is cooled down.** A story under a new link is the same story when a headline with at least three significant words passes the clustering threshold, or when the names and figures in its headline and summary overlap those of a covered article by at least 40%, with at least two in common. Comparing every word of the summaries would not work: two stories on one topic share much of their vocabulary ("new model", "available today"), but not their names and figures.
  - **Names** are capitalised words in the middle of a sentence, and a word that opens a sentence when it also opens another one or appears mid-sentence, and is never written in lower case (summaries tend to open with their subject). Days, months, honorifics, generic institutions (government, council, court, president...) and two-letter capitals (`AI`, `US`) do not count. A Title Case headline gives only its figures, and so do languages without capitals.
  - **Figures** are compared by value, so `$57bn` and `57 billion` match; identifiers such as `M5` or `GPT-6` as written. Bare years and plain numbers below 10 do not count.
  - **GitHub releases** are only matched by link: the next release of a project reads like the last one, but it is news.
- **Cool-down.** For each of the last 3 episodes that carried the same story, or a story of the same `scoring.families` entry, the score is multiplied by `edition.repeat_penalty` (0.5): a recurring story or theme has to beat fresh ones to get in. An episode counts once, even if it carried both.
- **Visible.** A covered story that still gets in is marked in `brief.md` with the episode that covered it, so the writer tells only what is new or drops it. `collect` prints why a story was cooled down, and `--show-all` also lists the articles dropped as already covered. `candidates.json` keeps both.

The engine does not decide whether a covered story brings something new: the score decides whether it gets in, and the writer decides what to say about it.
