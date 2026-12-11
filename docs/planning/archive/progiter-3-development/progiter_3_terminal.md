# M8: Width-aware native terminal presentation

## Scope and compatibility

The preferred progress API remains `ProgIter(items)` and `pm(items)`. This
milestone makes the existing `mode='terminal'` selector useful without Rich.
`mode='auto'` selects the native renderer for interactive non-dumb streams and
sparse log mode otherwise. No explicit mode still means the historical
standalone legacy format / historical manager backend selection. Changing that
default is a release migration decision (M10), not an incidental change here.

`mode='legacy'`, log text, JSONL, Rich, and silent/disabled behavior remain
unchanged. No background thread, new dependency, new iterator abstraction, or
change to the event schema is introduced. Only one new configuration option is
exposed: `ncols=None` or a positive integer. It is keyword-only and affects
native terminal presentation; the existing `dynamic_ncols` compatibility alias
still does nothing. Omit ncols for dynamic width detection.

## Renderer contract

`progiter._terminal` contains presentation helpers. They consume the existing
sample and configuration, not an independent counter or ETA estimator. Native
rendering is loaded lazily and invoked only at display/preview opportunities.
The iterator's counting and clock-probe hot path are unchanged.

1. Determine width using an explicit ncols, then the output stream's own file
   descriptor via `os.get_terminal_size`, then the positive `COLUMNS` value,
   then 80 columns. Re-evaluate at each display so a resize does not require a
   background poller. Reserve the last column against autowrap.
2. Keep numerical progress and the actual observed terminal outcome ahead of
   decorative or optional fields. A short description is preferred when it
   fits. Reserve a small bar at widths of at least 60 columns when practical;
   increase bar width only with available space, to at most 20 cells. The bar
   and percentage use count/total and are suppressed for nonpositive/unknown
   totals or `show_percent=False`. Counts beyond the estimate are not clamped;
   only the visual bar is clamped. At very small widths some fields necessarily
   disappear or clip, including an outcome longer than the entire line.
3. Use the existing time, rate, ETA, wall, and percentage flags. Drop optional
   fields that do not fit. Elapsed/ETA durations use compact microseconds,
   milliseconds, seconds, minutes, hours, and days. Rate and ETA come from the
   same sample as other backends. No ETA is shown after observed termination.
4. For ordinary counts, retain integer values with grouping separators. The
   explicit units `byte`, `bytes`, and `B` use IEC binary magnitude formatting.
   If numerator and denominator have different magnitudes, display both units;
   otherwise share a suffix. Other unit labels are verbatim after sanitization;
   large rates use decimal engineering prefixes. The display is rounded, but
   snapshot/event counts and rates stay in the original units. A chunksize
   changes the displayed rate as before and counts are labeled as chunks.
5. Sanitize description, postfix and unit fields to one bounded line. Strip
   control and format characters, unattached combining marks and variation
   selectors. Escape characters unavailable in the stream encoding before
   calculating width. Estimate combining mark widths as zero, wide/fullwidth
   and ambiguous widths as two, other characters as one. Preserve combining
   marks attached to the preceding base when clipping, using an ASCII `~`
   marker. ASCII width and clipping have direct fast paths. This is a
   conservative estimate, not a complete Unicode grapheme/layout engine;
   complex emoji and particular terminals may still differ.
6. For clearline=True, redraw with carriage return. On detected non-dumb POSIX
   terminals with TERM set, append ANSI erase-to-end-of-line; otherwise pad to
   the previous estimated width, bounded by the current width. A resize can
   cause an existing terminal emulator to reflow old rows; the renderer does
   not attempt to erase those historical wrapped rows. With clearline=False,
   produce newline-delimited snapshots without ANSI or carriage returns. This
   is not a sparse logging policy; use mode='log' for captured logs.
7. Always render the final observed status (`completed`, `closed`, `failed`,
   `cancelled`) for a started terminal task, even if its last running line
   already showed the final count. Termination remains idempotent, and an
   estimated total does not define the lifecycle boundary. No assumption about
   caller-body exceptions or abandoned iterators is added.

The plain manager continues to coordinate one current line at a time by ending
another task's current line before presenting its own. `pm.write()` remains
available for interleaved messages. This is not yet a multiline live display;
Rich remains the optional backend for that. Explicit terminal mode on a
non-TTY can still emit carriage returns; use auto or log for captures.

## Examples from a deterministic sample

40 of 100 seconds elapsed with 4,000 of 10,000 images processed, estimated rate
100 images/second, ETA 60 seconds:

```text
40 columns:  Processing ima~: 40% 4,000/10,000 image
60 columns:  Processing ima~: [##---] 40% 4,000/10,000 image | ETA 1m00s
80 columns:  Processing images: [###------] 40% 4,000/10,000 image | ETA 1m00s | 40s elapsed
100 columns: Processing images: [######---------] 40% 4,000/10,000 image | ETA 1m00s | 40s elapsed | 100 image/s
```

A binary transfer sample at 100 columns:

```text
Transfer: [##########----------] 50% 512 MiB/1 GiB | ETA 40s | 40s elapsed | 12.8 MiB/s
```

## Validation and measurements

Run the complete suite, including doctests, and the existing usability corpus:

```bash
python -m pytest -q progiter tests
python dev/benchmarks/llm_usability.py self-test
python dev/benchmarks/bench_terminal.py --repeat 5 --frames 3000
python dev/benchmarks/bench_overhaul.py --items 200000 --repeat 5
```

50 dedicated contract tests cover width limits (including extremely narrow
windows), resizing of real POSIX PTYs, encoding restrictions, sanitization,
combined/wide characters, redraw and append modes, byte/rate formatting,
unknown totals, flags, nested tasks, failure/cancellation, and legacy/log
preservation. An installed-guide example also exercises byte scaling. The
reference usability solutions continue to pass; no live models were evaluated.

Recorded CPython 3.13.5 local results are in
`progiter_3_terminal_benchmarks.json` (sample formatting cost, excluding I/O)
and `progiter_3_terminal_overhead.json` (mixed-library empty-loop benchmark).
The median formatting time was 4.78 us for legacy and about 8.36--8.59 us for
native terminal at the measured widths. These are ASCII sample timings with a
fixed width, not measurements of terminal I/O or resize system calls. The
empty-loop overhead estimates were approximately 88.3 ns/item for legacy,
86.1 for log and 98.6 for terminal in the matched 200,000-item run. These small
runtime differences are subject to variability and include startup and render
cost; no per-item speedup is claimed. The pure Python hot-loop performance
objective remains open for M9.

## Deferred

Exact Unicode grapheme width across terminals, Windows ANSI capability
validation, multi-row dependency-free presentation, optional notebooks,
background heartbeat/refresh, and additional display-widget APIs remain
unimplemented. Existing context-free lifecycle, standard Python composition,
and conservative log behavior take precedence over expanding the API.
