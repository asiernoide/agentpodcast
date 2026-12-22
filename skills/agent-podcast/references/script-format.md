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
- A line is `<HOST NAME>: text`. The label is the host name in capitals, case-insensitive, one word.
- Every block ends with `[Sources: 1, 4]`. The numbers are the story ids in `data/<edition>/brief.md`.
- Ids are separated by commas or spaces, and a range covers every id in it: `[Sources: 2-4]` is 2, 3 and 4. A second `[Sources: ...]` line in the same block adds to the first.
- A block that cites nothing, such as the opening or the closing, uses `[Sources: -]`.
- A block that translates names, quotes or dates from its sources gives the originals in a `[Translated: Londres = London; ...]` line. It is not read aloud. See [Translations](#translations).
- Blank lines are free. Text that does not start with a speaker label is ignored by the renderer; do not rely on it.
- Do not put markdown emphasis in spoken lines. It is stripped, but it makes the script harder to read.

## What `check` verifies

Errors stop the render:

- no blocks, a block with no speaker lines, or a missing `[Sources: ...]` line;
- a source id that does not exist in `selected.json`;
- anything in `[Sources: ...]` that is not an id or a range (`[Sources: 1 and 4]`);
- a speaker label that is not one of the configured hosts;
- a host who never speaks.

Warnings do not stop the render, but read them:

- fewer or more words than the target (below 60% or above 150%);
- three or more lines in a row by the same host, inside one block (not checked when the show has one host);
- a figure that does not appear in the articles of the stories cited by its block (every article clustered into a story counts);
- a quote, a name or a date that does not appear in those articles (see [Quotes, names and dates](#quotes-names-and-dates));
- a missing or long subtitle.

`check` also lists the stories in the brief that the script never cites. That is information, not a warning: most episodes leave some out.

`--strict` turns warnings into a failure, for when the user wants the cleanest possible run.

## Numbers

The validator compares values, not strings: `1.234,5`, `1,234.5` and `1 234,5` are the same number, and so are `1,500,000` and `1.5 million`. It understands `%`, `percent`, `thousand`, `million` and `billion`, and `k`, `m` and `bn` when they are written against the number (`25m`, `3bn`; `25 m` is not 25 million). A number only counts as found when it stands on its own in the cited text: `10` is not found in `2010` or in `10.5`. Years from 1900 to 2100 and single digits without a unit are not checked.

Units are compared too:

- A percentage needs a percentage in the cited text: `10%` is not supported by "a 10 billion deal".
- A figure with a scale needs the same value: `3.8 million` is supported by "3,800,000" or "3.8m", not by "3.8 points" or "3,800".
- A plain number is supported by the same value, or by the same number with a unit. The unit words above are English, so a script that says "10 por ciento" or "5 millones" is checked as `10` and `5`, and is found in "10%" or "5 million".

A warning means the figure is not in the cited text; open the link and verify it, and remove it only if you cannot. The check is a safety net, not proof: a figure can appear in a summary and still be used wrongly.

## Quotes, names and dates

Checked against the same text as the figures. A block with `[Sources: -]`, such as the opening, is compared with every story the script cites.

- **Quotes:** text between `"..."`, `“...”`, `„...“`, `«...»` or `「...」`. The cited text must have the same words in the same order; case, accents and punctuation do not count. In a quote cut with `...`, each part must be there.
- **Names:** capitalised words that do not open a sentence, plus words that are names wherever they stand: a capital inside (`OpenAI`, `iPhone`) or a numbered identifier (`GPT-6`). Each word counts: if the source only says `Altman`, a script with `Sam Altman` is flagged for `Sam`. Host names, the show title, two-letter capitals (`AI`, `EU`), common institutions (`Congress`), everyday capitals (`CEO`, `ONG`, `Navidad`) and words the script also writes in lower case are skipped. So are the names in `show.style` and in each host's `brief`: describe your sections and regular guests there.
- **Dates:** a day and month, a month or a weekday. The edition date and the publication date of the cited articles are always valid, and so is their weekday. `Nov. 25`, `25 November`, `25 de noviembre` and `2026-11-25` are the same date.

What to expect:

- The feed often carries only a summary, so a true name from the full article is flagged too. Open the link and verify it.
- A translated quote or name (`Londres` for `London`) only passes with its original: see [Translations](#translations).
- Opinions and asides are checked like the rest: `check` cannot tell them from the news. Plain talk never warns; a name, figure or date from outside the story does. Confirm that it is true and keep it: a warning is not a reason to cut a good line, and a script does not need zero warnings.
- An everyday word written with a capital may still be flagged: only the most common ones are listed, for the same six languages. If it states no fact, ignore the warning.
- A plain name that opens a sentence (`Nvidia said...`) is not checked.
- Months and weekdays are recognised in English, Spanish, French, German, Italian and Portuguese, in the language of `show.language`. In other languages only numeric dates are checked. For a source in another language, give the original of the date.
- German capitalises every noun, so there only names with a capital inside or a number are checked. In scripts without capitals, only the names written in Latin letters.

## Translations

When the show is in one language and the sources in another, `check` cannot know that `Junta de Paz` is `Board of Peace`. Tell it, in the block that says it:

```markdown
HOST: La Junta de Paz se reunió en Londres. «No he terminado», dijo su portavoz.
[Translated: Junta de Paz = Board of Peace; Londres = London; «No he terminado» = "I'm not done"]
[Sources: 2, 5]
```

- Left, as the script says it; right, copied from the source, in whatever language and script it is (`Xi Jinping = 習近平`). Separate pairs with semicolons.
- `check` looks for the right side in the stories the block cites. If it is there, the left side is accepted; if not, it warns. It cannot judge the translation itself.
- Only what is written differently needs a pair: `Nvidia` is `Nvidia` in both. A story told in your own words needs none for the words, only for its names.
- Figures are not covered: they are compared as numbers.

## Length

150 words per minute is the planning estimate. A 1500-word script is about ten minutes. Chinese and Japanese are written without spaces, so their characters are counted instead: two characters count as one word, which is about 300 characters a minute. Korean is spaced and counted by words. Punctuation and dashes are not words. Pauses and voice rate change the real duration; `render` reports the actual one.
