# Migrating from 2.x to 3.0

The common iterable API, stdout destination, optional context scopes, and
established compatibility aliases remain. The default output policy changes.

| Call | 3.0 behavior |
| --- | --- |
| `ProgIter(items)` | Stream-aware auto (terminal if TTY and TERM is not dumb; otherwise log) |
| `ProgressManager()` | Plain auto; does not discover/import Rich |
| `ProgressManager(mode='rich')` | Optional Rich presentation |
| `ProgIter(items, mode='legacy')` | Old formatting and display cadence |
| `ProgressManager(backend='auto')` | Deliberate historical backend selection if neither mode nor environment is specified |
| `ProgressManager(backend='progiter')` | Legacy plain presentation if neither mode nor environment is specified |
| `ProgressManager(auto_policy='tty')` | Historical explicit backend selection |

Explicit mode wins over `PROGITER_MODE`; compatible environment settings
win over omitted mode. Explicit Rich and none backend selections retain their
historical precedence over environment presentation. An incompatible explicit
mode/backend combination raises; an environment `rich` setting is ignored by
an explicit plain backend, and is not appropriate for standalone ProgIter.
`PROGITER_DISABLE` takes precedence over measurement. Manager task options
override manager defaults. Select a different stream using `stream=` (or
`file=`); terminal detection is on the task's actual destination.

Log mode has a sparse emission policy, not a compatibility wrapper for
legacy formatting. `clearline=False`, `verbose=3`, `freq`, `time_thresh`,
`format_message_parts` overrides, and old formatting options do not select
legacy implicitly. Opt in to `mode='legacy'` if you parse old output, customize
legacy rendering, or depend on its exact redraw/refresh cadence. For log/JSONL
use `min_interval`, `max_interval`, or explicit `refresh()`; `event_sink`
callbacks follow the selected mode's emission policy, not every increment.
`show_times`, `show_rate`, `show_eta` and `show_percent` remain presentation
options; the new renderers need not format these fields like 2.x.

`PROGITER_MODE=legacy` is a process-wide output migration escape hatch; for
old implicit Rich behavior use `ProgressManager(backend='auto')` explicitly
with no mode override. `mode='silent'` measures, whereas `enabled=False`
returns an unmeasured pass-through. The Python implementation remains fully
supported without a native wheel. Native binaries are private, optional,
and must use the stable ABI.

Lifecycle differences introduced during 3.0 development: exhaustion completes
a source; an observed partial close or application exception records the actual
outcome. A bare retained iterator cannot detect a caller's break or failure.
Use an explicit close or scope when early cleanup is needed. Reset starts a
new run; it does not rewind the source. Ordered `ProgressMapper.map` delivers
exceptions in input order; the compatibility `ProgressManager.map` retains
fail-on-observation behavior. See the installed `python -m progiter --examples`
guide and [architecture](architecture.md) for the complete current contracts.
