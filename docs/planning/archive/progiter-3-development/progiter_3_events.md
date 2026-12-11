# M5: Public snapshots and structured events

**Implementation baseline:** source commit `189877a61b0b` plus the M4
`progiter-m4-discoverability-overlay.tar.gz`. This overlay is incremental.

## Design

Keep the shared measuring engine and existing renderer snapshot. Public
`ProgressSnapshot` is an immutable projection of the same authoritative
count, status, elapsed time, rate and ETA, extended with explicit freshness and
identity. No duplicate counter or estimator exists. `ProgressEvent` wraps one
public snapshot with event kind, sequence and schema version. The JSONL
renderer and callback consume the same event. No per-item allocation, UUID,
clock read, callback or JSON serialization is introduced on the fast loop.
UUIDs are allocated lazily on first public observation or event delivery.

```python
from progiter import ProgIter, ProgressManager

with ProgIter(total=100, unit='byte', mode='jsonl', task_id='download') as p:
    p.update(100)
assert p.snapshot().status == 'completed'

received = []
with ProgressManager(backend='none', measure=True, event_sink=received.append) as pm:
    with pm(total=1, task_id='parent') as parent:
        list(pm(range(3), parent=parent, metadata={'batch': 1}))
        parent.update()
assert received[-1].event == 'terminal'
```

## Observation semantics

- `snapshot()` reads the configured clock if running, without sampling the
  estimator, changing the scheduler, rendering, or invoking extras/sinks.
  `snapshot(fresh=False)` avoids reading the clock. Both expose the current
  engine count even between clock samples. They may allocate identity on
  first use. Terminal elapsed timing is frozen, but the compatibility API
  still permits explicit changes to count/total/description after close.
- `sampled_count` and `sample_elapsed` locate the last count-changing sample
  (or the start sample). `seconds_since_progress` is the difference between
  observation and sample times when their counts agree. Otherwise it is
  unknown. This is **not** time since an actual item finished, nor a stall
  detector. Count corrections count as observed changes. Unsampled changes
  that cancel each other cannot be recovered from the counter alone.
- Rate is the existing sampled rate, expressed in count units per second,
  not `chunksize`-scaled display units. Nonpositive/unavailable/nonfinite
  rates are unknown. ETA is derived from the current count/total and sampled
  rate; it is not a new rate measurement. Partial closure/failure/cancellation
  have no ETA. Zero ETA alone does not imply successful termination.
- Created or disabled tasks have no timing sample. Disabled iteration leaves
  count and status untracked. Unknown or negative total becomes null. Known
  total is not automatically set on unknown-total exhaustion.
- `counting='yield'` describes an iterable-configured or active iterable run;
  `counting='manual'` otherwise. Explicit updates are additive in either mode.
  Initial count offsets are included in `completed`.
- `metadata` is copied at construction and exposed through a read-only
  mapping. String keys and JSON scalar values (finite floats only) are
  accepted; nested structures are deliberately deferred. `extra` captures
  constant postfix text. Dynamic extra callbacks are not invoked by public
  snapshots or JSONL; existing text renderers retain their behavior.

## Wire schema v1

`ProgressSnapshot.to_dict()` returns a detached dictionary. A lifecycle
`ProgressEvent.to_dict()` adds `schema_version`, `event` and `sequence` to
that dictionary. `to_json()` returns one strict JSON object without a newline;
JSONL writes the object plus a newline in one stream write and flushes it.
ASCII escaping preserves Unicode and escapes embedded control characters.
Timing estimates are finite seconds or null. Consumers should accept unknown
additional fields in version 1 and reject or negotiate unsupported versions.

| Field | Meaning |
|---|---|
| `schema_version` | Integer 1 |
| `event` | `start`, `progress`, `terminal` |
| `sequence` | Per-run emission attempt, starts at 1 |
| `task_id` | String, stable across resets of a task (caller-specified or generated) |
| `run_id` | Unique generated string, changes on reset; use with sequence for deduplication |
| `parent_id`, `parent_run_id` | Explicit parent task/run IDs, or null; captured at construction |
| `desc` | Task description |
| `status` | `created`, `running`, `completed`, `closed`, `cancelled`, `failed` |
| `enabled` | Whether measurement is enabled |
| `counting` | `yield` or `manual` |
| `unit` | Count unit label, default `item` |
| `completed`, `total`, `initial` | Current count, expected count or null, initial offset |
| `elapsed` | Observation time relative to start, seconds or null |
| `sampled_count`, `sample_elapsed` | Last count-changing sample or start sample, or null |
| `rate`, `eta` | Sampled positive rate and derived remaining seconds, or null |
| `seconds_since_progress` | Age of sample if sampled count agrees with current count, or null |
| `extra` | Constant postfix text or null |
| `metadata` | Object of JSON scalar values |

The parent link refers to the parent's current run at child construction; it
is not inferred from manager nesting, and is not silently rebound if the
parent resets. Explicit task IDs need not be globally unique, so run IDs
identify individual runs. `format_message()` in JSONL mode previews a snapshot
JSON object (not a delivered event) and does not advance the sequence.

## Delivery contract

- Start is emitted at begin; progress at display opportunities; terminal is
  emitted for every observed measured outcome, including closing before
  begin (terminal-only). Disabled tasks emit nothing. Repeated close/refresh
  do not produce another terminal event. A generator abandoned without
  deterministic closure cannot promise an immediate terminal event.
- JSONL shares log's minimum/maximum interval, milestone and ETA revision
  policy. Existing `show_*` flags are presentation controls; structured data
  remains present. The ETA flag can still affect the shared emission policy.
  Explicit refresh bypasses throttling. Managed `refresh_policy='manual'`
  suppresses automatic intermediate emissions. Callbacks in legacy, Rich,
  and silent measurement follow the engine display schedule. No heartbeat
  thread or independent sampling cadence is added.
- `event_sink` is a synchronous callable receiving `ProgressEvent`. It can
  coexist with any measuring presentation, including JSONL. Delivery is
  JSONL write+flush first, callback second. Callbacks must not reenter or
  mutate the task. Failure is propagated; original application exceptions
  take precedence over cleanup errors. Delivery is not transactional: a
  stream/callback can consume a record and then fail. Terminal attempts are
  not retried. Sequence gaps are possible after failed deliveries.
- JSONL manager `update_info` is an explicitly requested supplementary record
  with `schema_version`, `event='info'`, `task_id`, `run_id`, and `message`.
  Task IDs are null if no task is selected. It is not a lifecycle callback and
  does not advance lifecycle sequencing. No raw application exception message
  is automatically included in lifecycle events.
- Use a dedicated stream. Unrelated writes (including `print`, `ProgIter.write`,
  and explicit renderer overrides sharing that stream) cannot be made into
  valid JSONL by this library. Inter-thread/process atomicity, asynchronous
  sinks, delivery acknowledgements and remote transport are not promised.
  No network access or additional dependency is needed.
- Explicit `mode='jsonl'` or `PROGITER_MODE=jsonl` selects the plain manager
  when `backend='auto'`; explicit Rich/none backends retain their existing
  presentation. For Rich or silent task events, pass `event_sink`. Existing
  legacy/log formatting and default selection remain unchanged.

## Validation and benchmarks

Run the full test suite, including the separately supplied xdoctest archive
if it is not installed:

```bash
python -m pytest -q progiter tests
python dev/benchmarks/bench_output_budget.py
python dev/benchmarks/bench_overhaul.py --items 1000000 --repeat 7
```

See `progiter_3_event_output_budgets.json` and
`progiter_3_event_overhead.json` for raw results. JSONL is designed for
machine consumers, not minimum text bytes. In a deterministic ten-minute
steady workload, legacy produced 301 records / 20,431 bytes, log produced
13 / 810, and JSONL produced 13 / 5,749. Unknown-total and high-fanout workloads
can be larger than legacy in JSONL; reducing short-task noise is future work.
These are bytes, not tokenizer counts. Fast-loop benchmarks are preliminary,
not performance guarantees. The known adaptive fast-to-slow sampling defect
remains the M6 target.

## Next

M6: adaptive scheduling and performance. Preserve the public observation and
wire semantics, including distinctions between sampled count, current count,
and observation elapsed. Evaluate refresh latency and ETA quality in addition
to throughput. Consider improving the sparse policy for unknown totals and
many short child tasks without losing explicit failures.
