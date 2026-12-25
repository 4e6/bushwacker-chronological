---
type: Data Model
title: Source files & the period-year sort key
description: Formats of bushwacker_playlist.txt, bushwacker_excluded.txt, and subtitles/_index.tsv, and the [YEAR] sort key.
tags: [data, domain]
timestamp: 2026-08-10T00:00:00Z
---

# bushwacker_playlist.txt

Human-readable mirror of the playlist — only the included (period) videos, sorted
chronologically ascending. Each entry is 3 lines:

```
[ 1096]  Крестовые походы (с 1096)
        ▶ Крестовые походы
        https://www.youtube.com/watch?v=hq9QEJjYWuY
```

The `watch?v=<id>` lines are the authoritative record of playlist membership. A
header carries the `videos:` count and `last synced:` date.

`last synced:` (present in **both** files) is *the date the sync loop last touched
this file* — the classifier bumps it when it edits one, and the
[keepalive](/architecture/keepalive.md) bumps it monthly otherwise. It is **not**
evidence that a sync succeeded that day: the keepalive writes it unconditionally
and never runs `detect_new.py`, so during a run of failing nights the date still
advances. For "did the sync actually work", read the workflow runs or ops-watch.
Nothing parses the field; it is informational.

# bushwacker_excluded.txt

Channel videos deliberately **not** in the playlist (Shorts + meta), one per line:
`[SHORT|META]  <video_id>  <title>  — reason`. Exists so they aren't re-detected
as "new" every sync.

> **Invariant:** the video ids in these two files together = **every** channel
> video already classified. New-video detection depends on it — see
> [files as source of truth](/domain/source-files.md#why-the-files-are-the-source-of-truth).

# The `[YEAR]` sort key

`[YEAR]` = the year the video's **main body** starts: the era that fills most of its
runtime. Negative = BCE, positive = CE, smaller = older; the file sorts ascending.
A run-up doesn't count, however long, and neither does an endpoint the video only
reaches at the close. Period labels stay in Russian, matching the existing style.

Exceptions, each because the plain rule would put the video somewhere odd to watch:

| Case | Year | Example |
|---|---|---|
| Title states a range and the content matches | start of the range | Корё → 935 |
| Broad survey | start of the period it declares | «Мир в 19-м веке» → 1800 |
| A region's origins: its civilizations, first states or the beginning of its history | the first culture or state it covers in its own right, even if later ones fill more of it | «Первые цивилизации Америки» → -1500 (Olmecs), «Цивилизации Чёрной Африки» → -500 (first iron cultures), «Начало японской истории» → -300 (Yayoi) |
| A country's or city's whole story, founding to about the present | its founding, even if the early years get little time | Южная Африка → 1652, Сингапур → 1819 |
| Older history told only to explain a later subject | the later subject | «Ликбез по Сирии» → 2011 |

**The order of lines is what the live playlist follows**; `[YEAR]` only helps choose
the line. So ties are settled by position, and a line may sit slightly out of year
order to keep a numbered series together. The steps for choosing the line are in
`scripts/classify_prompt.md`.

## Why the main body

The playlist should feel like moving from ancient to modern, and that is decided by
what is on screen most of the time. «Изобретение цивилизации» was keyed -3500 for
Sumer, which it reaches in the last minutes of three hours; most of it is prehistory,
yet it played after Predynastic Egypt.

## Rejected alternatives

- **The earliest date mentioned.** Most episodes open on deep background, so nearly
  everything would drift early.
- **The start of the earliest *important* part.** Ambiguous exactly where it matters:
  «Докитайская история Китая» would open the playlist for its rice farming, though
  most of it is the Bronze Age.
- **The midpoint of the span.** Drags long national histories late, away from where the
  viewer first meets the country.

# subtitles/_index.tsv

`year, video_id, source, srt_file, title` in playlist order — the record of where
each subtitle came from. `source` ∈ `yt-auto` | `yt-manual` | `supadata` |
`whisper`. See [subtitle mirror](/architecture/subtitles.md).

# Why the files are the source of truth

The two text files are authoritative; the live playlist is *derived* from them.
The `watch?v=<id>` lines in `bushwacker_playlist.txt` plus the `[SHORT|META]` ids
in `bushwacker_excluded.txt` together are the record of every channel video
already classified.

- New-video detection is a stable **ID set-difference** (channel ids − known ids),
  so a missed upload is simply caught on a later run.
- The change log is the git history of these files (the merged sync PRs).
- Writes to YouTube are one-directional and deterministic
  ([apply job](/architecture/nightly-sync.md#job-apply)). The code never deletes, and
  unattended it only inserts, so the worst case is a misplaced entry — fixable by
  [moving its lines](/playbooks/operating-the-nightly.md#recovery).

# Rejected alternatives

- **Read playlist state live from YouTube.** Anonymous reads
  [cap at 100 items](/integrations/youtube-innertube.md) and the playlist has more;
  titles and dates change, and videos get (un)listed out of order, so the live
  list is not a stable record of what was classified.
- **Detect new uploads by "last video id" or upload date.** Out-of-order
  (un)listing breaks both; the id set-difference does not.
