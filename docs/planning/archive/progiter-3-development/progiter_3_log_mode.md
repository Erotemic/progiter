# ProgIter 3: agent-friendly append-only logging (M3)

This tranche builds on the [roadmap](progiter_3_roadmap.md),
[M0/M1](progiter_3_lifecycle.md), and [M2](progiter_3_shared_engine.md).
It introduces an opt-in renderer for captured output, CI and agent harnesses.
It deliberately does not change the historical default presentation.

## Usage

```python
from progiter import ProgIter, ProgressManager

for item in ProgIter(range(1000), desc='Index images', mode='log'):
    pass

with ProgressManager(mode='log', min_interval=10, max_interval=60) as pm:
    with pm(total=1000, desc='Index images') as task:
        task.update(1000)
```

For existing scripts that have not explicitly selected a conflicting mode:

```bash
PROGITER_MODE=log python my_script.py
PROGITER_MODE=auto python my_script.py
PROGITER_MODE=log PROGITER_MIN_INTERVAL=10 PROGITER_MAX_INTERVAL=60 python my_script.py
PROGITER_DISABLE=1 python my_script.py
```

Illustrative records (the actual timings depend on the work):

```text
Index images: started, 0/1000, 0%, elapsed=0s
Index images: running, 400/1000, 40%, elapsed=20s, rate=20/s, ETA=30s
Index images: completed, 1000/1000, 100%, elapsed=50s, rate=20/s
```

## Configuration contract

| Setting | Meaning |
| --- | --- |
| `mode=None` (omitted) | Use `PROGITER_MODE` if set; otherwise preserve historical legacy output/backend. |
| `mode='legacy'` | Existing plain formatter, including caller's `clearline` and verbosity preferences. |
| `mode='terminal'` | For now, existing plain terminal formatter, honoring existing flags. A new native terminal renderer is M8. |
| `mode='auto'` | Terminal if the actual output stream reports `isatty()` and `TERM` is not `dumb`; otherwise log. Missing/failing TTY detection is treated as noninteractive. |
| `mode='log'` | Append-only output even when the stream is a TTY or PTY. No background thread. |
| `min_interval` / `PROGITER_MIN_INTERVAL` | Minimum seconds between automatic intermediate log records, default 10. Zero allowed. |
| `max_interval` / `PROGITER_MAX_INTERVAL` | Desired maximum gap at sampling opportunities, default max(60, min_interval). Must be positive, finite, and at least min_interval. |
| `PROGITER_DISABLE` | Administrative global disable, independent of mode; true overrides explicit enabling and silent measurement. Accepted true/false spellings: 1/0, true/false, yes/no, on/off (case-insensitive); unset/empty is false. |

Explicit task arguments override explicit manager task defaults, then the
environment, then library defaults. `None` means inherit for the three new
settings. Invalid relevant environment settings raise actionable errors at
construction. `PROGITER_DISABLE` is intentionally a global override rather
than an ordinary default. No environment reads are performed per item.
`time_thresh` / `mininterval` retain their role in the existing measurement
scheduler; in log mode the threshold is capped at the desired maximum gap.

An explicitly selected mode on `ProgressManager(backend='auto')`, or a mode
provided by `PROGITER_MODE`, selects the plain backend (no Rich import). A
plain manager can use per-task modes. Explicit `backend='rich'` and
`backend='none'` retain their backend contracts and ignore the environment's
mode; combining an explicit non-plain backend with a manager `mode` is an
error. A task cannot switch a Rich live display to log rendering after its
manager is constructed. Select `ProgressManager(mode='log')` or a plain
manager at creation. Historical `auto_policy` and Rich auto-selection remain
in effect when no mode is selected. `PROGITER_DISABLE=1` selects the disabled
none backend for the public manager, even if Rich is requested.

Output still defaults to stdout; `stream` and `file` select another stream.
Caller-owned streams are not closed. No new color configuration is needed
for this tranche: both plain log output and the existing terminal formatter
are color-free. `PROGITER_COLOR` and `jsonl` are not implemented here.

## Emission policy and measurement

`progiter._log.LogPolicy` consumes the existing engine's immutable internal
snapshots. It retains only the most recent emitted snapshot. No independent
counter, clock window, or ETA estimator is introduced. The engine's scheduler
observation marker is distinct from this emitted-record marker; a suppressed
observation cannot reset the log policy's elapsed gap.

Every started measuring run emits a start record and exactly one observed
terminal outcome (completed, closed, cancelled, failed), unless output fails.
A task closed before start remains silent. As specified in M1, iterator counts
are yielded items, not a guarantee that caller processing succeeded; observed
source exhaustion or explicit lifecycle termination determines the outcome.
Exceptions that occur in the body of a bare for-loop are not necessarily
visible to an iterator. Use a context manager to observe them deterministically.

Automatic intermediate emission is eligible after `min_interval` and occurs
if one or more of these conditions holds:

- A known positive total crosses a 10% milestone relative to the last report.
- An unknown/zero-total task changes count.
- The total or description changes.
- A displayed ETA becomes available, or the predicted finish time changes by
  at least max(10 seconds, 25% of the last reported ETA). Comparing finish
  times avoids treating the usual countdown as a revision. ETA-based emission
  requires a changed count and visible ETA.
- `max_interval` elapses, when an observation opportunity is available.

Multiple crossed milestones coalesce into one current record. An explicit
`refresh()`, `display_message()` or `step(force=True)` bypasses throttling,
retaining existing explicit-display behavior. Use `set_postfix(...,
refresh=False)` and `set_description(..., refresh=False)` inside hot loops.
Managed `refresh_policy='manual'` suppresses automatic records; `eager`
changes sampling, not the log emission minimum. Start and terminal records
bypass all ordinary throttling. Reset clears the last emitted snapshot.

A cooperative `update(0)` can advance observed elapsed time without inventing
completed work or adding a zero-count rate sample. An idle record says
"no count change since previous report" (not "stalled", "dead", or even
"no progress occurred"). Such records omit the stale rate and ETA. A task
blocked in user code cannot emit another record until it is observed; the
existing adaptive sampler can also delay observations when the workload
changes. The maximum interval is not a hard synchronous wall-clock bound.
M6 will improve adaptive sampling; background heartbeat is a separate,
opt-in capability to consider later.

Descriptions, extras and manager info records are sanitized and bounded
(100, 120 and 240 input characters respectively, with a truncation suffix).
Control and format characters and line separators are replaced by spaces;
non-encodable characters are escaped for narrow stream encodings. The
renderer writes a single newline-terminated record per emission, with no
cursor redraws. It does not automatically print item values or exception
messages. Application-supplied extras still require the caller's discretion.
Display-only callbacks execute only on actual rendering or explicit formatting,
not on suppressed observations. Legacy `show_times`, `show_percent`,
`show_rate`, `show_eta`, `show_total`, `show_wall` flags are respected.

## Validation and measured budgets

`tests/test_log_mode.py` includes deterministic clock tests, lifecycle and
reset, output suppression, dynamic totals, ETA revision vs normal countdown,
zero-count observations, metadata sanitization, ASCII streams, explicit
refresh, configuration precedence/errors, nested tasks, real subprocess
pipes and POSIX PTYs. The shared backend conformance fixture also exercises
log-managed tasks. Existing legacy/Rich/null tests remain intact.

Run:

```bash
python -m pytest -q -o addopts='' -p no:doctest tests
python dev/benchmarks/bench_output_budget.py
python dev/benchmarks/bench_overhaul.py --items 1000000 --repeat 7
```

The [output-budget report](progiter_3_output_budgets.json) compares legacy and
log modes on identical simulated manual-update workloads and a two-second
sampling threshold. It counts nonempty captured redraw/line records and
UTF-8 bytes, not visible screen lines. The benchmark can optionally measure
actual tokens using `--tokenizer cl100k_base` with tiktoken installed. No
tokenizer was available for this run; byte counts are not token counts.

| Workload | Legacy records | Log records | Legacy bytes | Log bytes |
| --- | ---: | ---: | ---: | ---: |
| Fast | 2 | 2 | 128 | 100 |
| Steady (600 simulated seconds) | 301 | 13 | 20,431 | 810 |
| Unknown total | 301 | 62 | 13,844 | 3,211 |
| Variable | 154 | 10 | 10,781 | 642 |
| Cooperative idle | 302 | 18 | 19,895 | 1,161 |
| 100 short child tasks | 206 | 202 | 12,973 | 9,976 |

All log cases produce zero carriage returns. The steady workload produces
about 96% fewer bytes. Legacy and log have deliberately different reporting
policies; this is not an ETA quality or timing comparison. High fan-out
still incurs two records per started child; future coalescing must preserve
terminal failures and meaningful status. Explicit refresh can also defeat
sparsity; this is documented, not an automatic output-budget guarantee.

The [local overhead report](progiter_3_log_overhead.json) shows 79.94 ns/item
for the legacy default and 79.66 ns/item for log above bare iteration
(CPython 3.13.5, Linux, one million items, median of seven runs). These are
preliminary empty-loop results, not a statistically established speedup.
Disabled overhead remains effectively zero. M6 owns the hot-loop optimization.

## Remaining work

M3 provides the first useful opt-in agent mode. M4 should prioritize concise
local API documentation and tested examples, including shell-level opt-in.
M5 should provide stable task identity, public snapshots and JSONL without
making the log string a machine protocol. Further M3 follow-ups include
competitor-matched output/token benchmarks, per-manager output budgeting and
high-fan-out coalescing; M6 is needed for robust sampling responsiveness.
Default-policy migration, richer terminal presentation, robust cross-thread
or cross-process output routing, and background heartbeat are intentionally
not part of this patch. Full doctests could not run in the local environment
because xdoctest is not installed.
