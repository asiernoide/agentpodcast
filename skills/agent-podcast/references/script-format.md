# Script format

The script is a Markdown file with YAML frontmatter. The engine parses it, the validator checks it, and the renderer turns it into audio. The markers are always English, even when the content is not.

## Shape

```markdown
---
edition: 2026-11-25
subtitle: Short title
---

## 01 · Block title
HOST: First line.
COHOST: Reply.
[Sources: 1, 4]

## 02 · Another block
COHOST: ...
HOST: ...
[Sources: 3]
```

## Rules

- `edition` is `YYYY-MM-DD` (or a plain label: letters, digits, `-`, `_`) and must match a directory in `data/`. If it is missing, the folder the script is in is used, so `data/<edition>/script.md` works without it.
- `subtitle` is 2 to 6 words. It becomes `<show> #<n> · <subtitle>` and the ID3 title. Keep it under 60 characters.
- A block starts with `## ` (two hashes). `###` starts an appendix and is ignored by the parser and the renderer.
- A line is `<HOST NAME>: text`. Use the one-word capitalized label from the brief, or the configured host name; matching is case-insensitive. Bold or italics around the label, a list marker before it, a space before the colon and a full-width colon (`：`) are accepted.
- Every block ends with `[Sources: 1, 4]`. The numbers are the story ids in `data/<edition>/brief.md`.
- Ids are separated by commas or spaces, and a range covers every id in it: `[Sources: 2-4]` is 2, 3 and 4. A second `[Sources: ...]` line in the same block adds to the first.
- A block that cites nothing, such as the opening or the closing, uses `[Sources: -]`.
- Blank lines are free, and so are rules such as `---`. Any other line inside a block needs a speaker label: the renderer cannot say it otherwise, so `check` reports it. Keep each spoken line on one line.
- Do not put markdown emphasis in spoken lines. It is stripped, but it makes the script harder to read.

## What `check` verifies

Errors stop the render:

- no blocks, a block with no speaker lines, or a missing `[Sources: ...]` line;
- a source id that does not exist in `selected.json`;
- anything in `[Sources: ...]` that is not an id or a range (`[Sources: 1 and 4]`);
- a speaker label that is not one of the configured hosts;
- any other line inside a block that would not be spoken, such as a sentence that continues on the next line, a quote or a label with no text;
- a host who never speaks.

Warnings do not stop the render, but read them:

- fewer or more words than the target (below 60% or above 150%);
- three or more lines in a row by the same host, inside one block (not checked when the show has one host);
- a figure that does not appear in the articles of the stories cited by its block (every article clustered into a story counts, with its full text when `edition.fetch_articles` is on, or its feed summary);
- a missing or long subtitle.

`check` also lists the stories in the brief that the script never cites. That is information, not a warning: most episodes leave some out.

`--strict` turns warnings into a failure, for when the user wants the cleanest possible run.

## Numbers

The validator compares values, not strings: `1.234,5`, `1,234.5` and `1 234,5` are the same number, and so are `1,500,000` and `1.5 million`. It understands `%`, `k`, `m`, `b`/`bn` and `T`/`tn` written against the number (`25m`, `3bn`, `$57B`, `4tn`; `25 m` is not 25 million, and `40t` is not 40 trillion). It also reads the words for thousands, millions and percent in English, Spanish, French, German, Italian and Portuguese (both Brazilian and European), generated from Unicode CLDR and stored in `scripts/figure_words.py`. A number only counts as found when it stands on its own in the cited text: `10` is not found in `2010` or in `10.5`. Years from 1900 to 2100 and single digits without a unit are not checked.

Some words mean different powers in different languages: `billion` is 10⁹ in English but 10¹² in French and German, and Spanish `billón` is 10¹². In the script the show's `language` decides. In the cited text the source language is unknown, so `billion` is always read as the English one. That catches "57 billion" translated as "57 Billionen"; the price is a warning when a German or French source says "1 Billion" in the singular. Every other word (`millones`, `Milliarden`, `Billionen`, `trilhões`) has one meaning and is read the same everywhere.

Units are compared too:

- A percentage needs a percentage in the cited text: `10%` is not supported by "a 10 billion deal".
- A figure with a scale needs the same value: `3.8 million` is supported by "3,800,000", "3.8m" or "3,8 millones", not by "3.8 points" or "3,800".
- A plain number is supported by the same value, or by the same number with a unit the check does not know.

The day of the edition's own date is not checked the first time the first block says it (`Thursday, 24 December`). Any other date is.

A warning means the figure is not in the cited text; open the link and verify it, and remove it only if you cannot. A script does not need zero warnings. The check is a safety net, not proof: a figure can appear in a summary and still be used wrongly.

## Length

150 words per minute is the planning estimate. A 1500-word script is about ten minutes. Chinese and Japanese are written without spaces, so their characters are counted instead: two characters count as one word, which is about 300 characters a minute. Korean is spaced and counted by words. Punctuation and dashes are not words. Pauses and voice rate change the real duration; `render` reports the actual one.
