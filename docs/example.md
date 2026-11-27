# A worked example

A two-host daily show about gaming, AI, tech and world news, delivered to Telegram from Hermes. **The Tea** is hosted by Melina and Ranni with two English voices, the second slightly lower. Four feeds are enough to start.

```yaml
# config/show.yaml (only what differs from the template)
show:
  title: "The Tea"
  language: en-GB
  target_words: 1200
  style: "Two friends spilling the day's news over tea. Quick, warm, no filler."
edition:
  target_stories: 8
  max_per_source: 2
hosts:
  - {name: Melina, voice: en-GB-SoniaNeural, brief: "Calm, connects the dots."}
  - {name: Ranni, voice: en-GB-LibbyNeural, pitch: "-8Hz", brief: "Dry wit, asks why it matters."}
topics:
  world:  {weight: 1.2, quota: 3}
  ai:     {weight: 1.1, quota: 2, keywords: [model, agent, OpenAI, Anthropic, Google]}
  tech:   {weight: 1.0, quota: 2, keywords: [chip, security, launch]}
  gaming: {weight: 0.9, quota: 2, keywords: [Nintendo, PlayStation, Xbox, Steam]}
```

```yaml
# config/sources.yaml
sources:
  - {id: eurogamer, url: "https://www.eurogamer.net/feed", topic: gaming}
  - {id: verge_ai, url: "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", topic: ai}
  - {id: ars, url: "https://feeds.arstechnica.com/arstechnica/index", topic: tech}
  - {id: bbc_world, url: "https://feeds.bbci.co.uk/news/world/rss.xml", topic: world}
```

## Where the eight stories come from

This is a real `collect` run with exactly this configuration (25 November 2026, 23:00 UTC):

```mermaid
flowchart LR
    subgraph feeds["Entries in each feed"]
        direction TB
        eg["Eurogamer · 100"]
        vg["The Verge AI · 10"]
        ar["Ars Technica · 20"]
        bb["BBC World · 32"]
    end

    subgraph window["Inside the 36 h window"]
        direction TB
        eg2["gaming · 27"]
        vg2["ai · 10"]
        ar2["tech · 20"]
        bb2["world · 28"]
    end

    eg --> eg2
    vg --> vg2
    ar --> ar2
    bb --> bb2

    eg2 & vg2 & ar2 & bb2 --> items["83 usable items<br/>83 clusters: no story was<br/>covered by two feeds"]
    items --> rank["Ranked by score<br/>source × topic weight × freshness<br/>× keywords × impact × penalties"]
    rank --> cap{"Limits, best first"}
    cap -- "15 skipped:<br/>max_per_source = 2" --> skipped["dropped"]
    cap -- "8 taken" --> picked["2 world · 2 ai<br/>2 tech · 2 gaming"]
    cap -- "60 never reached:<br/>target_stories = 8" --> skipped
```

What it tells you about the configuration:

- **The feed cap decided everything.** With four feeds and `max_per_source: 2`, the edition is two stories per feed. The `world` quota of 3 never mattered, because BBC World was capped at 2 first.
- **To change the mix, change the feeds, not the weights.** A second world feed (or `max_per_source: 3`) is what lets world news take a third slot.
- **Clustering found nothing to merge,** because each feed covers a different topic. Corroboration only helps when two feeds can report the same story.

`collect --show-all` prints the dropped stories too, which is the quickest way to tune a show. The rules behind each step are in [How stories are selected](selection.md).

## Delivery

In Hermes, the daily job sends its run summary to Telegram, and the agent sends the episode itself as a document:

```bash
hermes cron create "0 8 * * *" --name "The Tea · daily episode" \
  --skill agent-podcast --deliver telegram \
  "Produce today's episode of The Tea. The show directory is ~/Podcasts/the-tea."
```

```bash
hermes send -t telegram "MEDIA:$HOME/Podcasts/the-tea/output/<edition>.mp3"
```

This is an illustration, not a bundled configuration: `init` creates the files and the skill fills them from your answers.
