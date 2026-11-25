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

- `edition` is `YYYY-MM-DD` and must match a directory in `data/`. If it is missing, the file name is used.
- `subtitle` is 2 to 6 words. It becomes `<show> #<n> · <subtitle>` and the ID3 title. Keep it under 60 characters.
- A block starts with `## ` (two hashes). `###` starts an appendix and is ignored by the parser and the renderer.
- A line is `<HOST NAME>: text`. The label is the host name in capitals, case-insensitive, one word.
- Every block ends with `[Sources: 1, 4]`. The numbers are the story ids in `data/<edition>/brief.md`.
- A block that cites nothing, such as the opening or the closing, uses `[Sources: -]`.
- Blank lines are free. Text that does not start with a speaker label is ignored by the renderer; do not rely on it.
- Do not put markdown emphasis in spoken lines. It is stripped, but it makes the script harder to read.

## What `check` verifies

Errors stop the render:

- no blocks, a block with no speaker lines, or a missing `[Sources: ...]` line;
- a source id that does not exist in `selected.json`;
- a speaker label that is not one of the configured hosts;
- a host who never speaks.

Warnings do not stop the render, but read them:

- fewer or more words than the target (below 60% or above 150%);
- three or more consecutive lines by the same host;
- a figure that does not appear in the summaries of the sources cited by its block;
- a missing or long subtitle;
- cited sources that are never used.

`--strict` turns warnings into a failure, for when the user wants the cleanest possible run.

## Numbers

The validator compares values, not strings: `1.234,5`, `1,234.5` and `1 234,5` are the same number. It understands `%`, `thousand`, `million`, `billion`, `k`, `m` and `bn`. A warning means the figure is not in the cited text; open the link and either verify it or remove it.

## Length

150 words per minute is the planning estimate. A 1500-word script is about ten minutes. Pauses and voice rate change the real duration; `render` reports the actual one.
