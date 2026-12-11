# ProgIter 3: shared engine and backend conformance (M2)

This tranche builds on [M0/M1](progiter_3_lifecycle.md) and the
[roadmap](progiter_3_roadmap.md). The old independent Rich and disabled-manager
iteration/accounting implementations have been removed. The original
`ProgIter` remains the single measuring engine. M2 does not attempt the
adaptive scheduler redesign, sparse logging, or the public event protocol.

## Architecture and invariants

```text
ProgIter (counting, lifecycle, scheduling, rate, ETA)
    |
    +-- legacy plain text rendering
    |
    +-- ManagedProgIter (manager ownership and display policy)
          +-- plain text
          +-- RichProgIter (snapshot projection into Rich rows)
          +-- _NullProgIter (no output)
```

- All measuring tasks use the same iterator, lazy manual start, termination,
  reset, context management, counting, and estimation implementation. They
  share the tqdm and legacy compatibility methods. Each yielded item counts
  once; an explicit update adds to that count.
- `ProgIter._snapshot()` produces an immutable internal `_ProgressSnapshot`
  containing description, outcome, count, total, initial offset, sampled
  elapsed time, recent rate and ETA. It does not read the clock or invoke a
  user-supplied extra callback. A snapshot can contain a newer count than the
  most recent clock sample. Negative totals normalize to unknown in snapshots;
  no public `snapshot()` contract or serialization format is promised yet.
- The existing engine owns mutable measurement state and the hot loop. We
  intentionally did not introduce a separate per-item state object or virtual
  call on every iteration. The display hook `_render_message()` executes at
  display boundaries, not on every item. Legacy `format_message_parts()` remains
  an extension point for plain rendering. `_scheduled_display()` distinguishes
  automatic displays from explicit refresh and terminal display.
- Rich's task count and total are presentation copies. Custom columns read
  the engine snapshot for rate, ETA, elapsed time, percentage and lifecycle
  status. Rich may still maintain internal timing for its own row mechanics;
  it is not an independent source of measurement truth. The visual bar can
  reach full before actual successful completion; the status column expresses
  the observed outcome. A final Rich snapshot is always published for a started
  run, even if the legacy text renderer would elide an identical final line.
- Manager creation does not start a Rich live session merely to construct a
  task. An explicit manager context or the first measuring task starts it.
  An implicit session stops when its last started task finishes; transient
  rows are removed before stopping. Reset removes the previous Rich row and
  a new run re-registers the task on begin.
- A manager owns its registered tasks until termination. On stop/context exit,
  unfinished measuring tasks close; on observed exception they fail or cancel
  according to the existing lifecycle contract. The original application
  exception is preserved even if cleanup fails. Retain and resume a single
  iterator when consuming a task in multiple stages.
- Nested plain tasks sharing the same stream coordinate line breaks, but no
  longer mutate each other's sampling frequency or adjustment settings.

## Disabled versus silent measuring

`enabled=False`, `disable=True`, or `verbose=0` disables task measurement.
A disabled iterator is a direct pass-through to the source iterator, does
not sample the clock, emits nothing, does not track status/count, and is not
registered with the manager. In particular a disabled task's status remains
`created` even after its iterable is exhausted. This matches M1 standalone
semantics and replaces the old null manager's inconsistent accounting.

`ProgressManager(backend='none')` remains disabled by default. The explicit
opt-in `measure=True` selects a silent measuring task using the same engine:

```python
from progiter import ProgressManager

with ProgressManager(backend='none', measure=True) as pm:
    task = pm.progiter(range(3))
    assert list(task) == [0, 1, 2]
assert task.n == 3
assert task.status == 'completed'
```

The silent path counts and estimates, but never renders, flushes a stream,
or evaluates a display-only extra callback. `enabled=False` overrides
`measure=True`, and per-task disable still works. `measure` is supported only
for the none backend. A manager with `enabled=False` selects the disabled
none backend even if Rich was explicitly requested, avoiding the Rich import.
Silent measurement is not a zero-cost fast path; use disabled mode for that.

## Compatibility decisions and scope

| Surface | M2 behavior |
| --- | --- |
| `begin`, `end`, `update`, `step`, `close`, context, `status`, `n`, `reset` | Same measuring contract for standalone, plain-managed, Rich and silent paths. `end()` / `stop()` share the standalone return convention. |
| `desc`, `total`, `initial`, `label`, `length`, `start`, `miniters`, `mininterval`, `disable`, `file` | Common constructor normalization. Rich retains its historical positional argument order; formerly ignored unknown kwargs now raise an error. Length hints use the shared inference logic. |
| `set_description`, `set_postfix`, `set_postfix_str`, `set_extra` | Common methods; mappings and callable extras work on Rich. `set_extra` is evaluated on display rather than forcing a separate Rich update. |
| `refresh_policy` on managed tasks | `auto` aliases `throttle` (shared engine scheduler); `eager` fixes frequency to 1 and interval to 0; `manual` suppresses scheduled displays but allows start/final/explicit refresh or forced step. Explicit verbosity presets still override the corresponding constructor settings. No implicit manager verbosity preset overrides explicit `adjust`/`clearline` anymore. |
| `time_thresh=None` / `mininterval=None` on managed tasks | Legacy Rich spelling normalized to zero seconds; regular frequency/scheduling rules apply. |
| Rich `unknown_total_policy` | `complete` synthesizes a known total *only in the display* for successful unknown-total runs; `keep` leaves it unknown. Failure/closure never invents a total. A known-to-unknown transition recreates the Rich row because `Progress.update(total=None)` means keep the old total. Rich row IDs are not stable task identities. |
| `transient`, `remove`, `spinner`, visual presentation | Rich transient rows are removed on termination; explicit remove closes the task and removes its row. Plain text cannot erase previously emitted output. The Rich status column replaces the former generic spinner; `spinner` is still accepted (it was not an effective per-task toggle). Rich's optional presentation flags do not constitute a guarantee of parity with all legacy plain formatting flags. |
| Streams | Plain keeps the existing default stdout and per-task stream support. A Rich manager can now set its console stream; tasks attached to a live group share that console. Per-task Rich routing (including nested managers with different streams) remains unsupported; it was not honored by the old Rich manager either. |
| Disabled mode | No count or lifecycle tracking, including manual updates. No Rich import for a disabled public manager. |
| Manager exit and reset | Registered tasks now terminate on manager exit; reset re-registers on next begin. A terminal measuring task must be reset before reuse, even in Rich. A retained active iterator must be exhausted or closed before reset. |

The default `backend='auto'` selection policy and default standalone text
format are unchanged. We have not made Rich itself unthreaded or made shared
progress objects thread-safe. Rich live rendering remains optional and may
use a background thread. General manager nesting/ownership across contexts,
terminal routing and concurrency belong to M7; do not interpret the basic
ownership fixes here as a full concurrency guarantee.

## Validation

`tests/test_backend_conformance.py` runs the same manual, iterable, reset,
exception, dynamic-total, disabled and cleanup scenarios across standalone,
plain manager, Rich and silent measuring implementations. Additional tests
cover exact snapshot projections, unknown totals, transient rows, manager
refresh policies, optional dependency avoidance, and implicit session lifetime.
The preexisting nested test now retains the same iterator between its two
consumption stages; the previous test created a new iterator and consumed an
extra item because of its zip argument order. It now asserts the exact count
and successful exhaustion.

```bash
python -m pytest -q -o addopts='' -p no:doctest tests
python dev/benchmarks/bench_overhaul.py --items 1000000 --repeat 7
```

Local executable tests: 123 passed, 2 skipped (manager-only tests on the
standalone fixture), 1 strict xfail (the original M6 adaptive-sampling target).
Rich was installed and its tests ran. The configured full xdoctest suite was
not run because xdoctest is unavailable in this environment. No multi-platform
CI validation has been performed.

Matched M1/M2 empty-loop measurements using the expanded benchmark harness,
CPython 3.13.5, Linux x86-64, 1 million range items, seven randomized samples per
case, output directed to devnull (overhead above median bare loop, ns/item):

| Case | M1 | M2 |
| --- | ---: | ---: |
| Disabled standalone | 0.69 | 0.12 |
| Default standalone | 76.50 | 77.77 |
| Homogeneous standalone | 77.10 | 76.84 |
| Plain manager | 77.92 | 77.44 |
| Disabled manager | 10.66 | 0.17 |
| Rich manager | 261.22 | 78.86 |

Full samples: [progiter_3_backend_benchmarks.json](progiter_3_backend_benchmarks.json).
These are preliminary local measurements from consecutive benchmark suites;
sub-nanosecond differences are noise-scale, not speed guarantees. Refresh
policies differ across implementations, especially the old Rich per-item
accounting and new adaptive engine, so the comparison does not establish equal
responsiveness. The known standalone M1 overhead regression relative to the
original source is not solved. Cold start, memory, output volume, latency,
and realistic workloads still require the expanded M0/M6 benchmark matrix.

## Next milestone

M2's core unification and internal snapshot boundary are in place. M3 should
build an append-only log presentation on that same engine, not a new iterator.
Prioritize terminal outcomes, sparse meaningful reports, explicit refresh,
stream capabilities, environment configuration precedence, captured-output
budgets, pipe and PTY tests, and avoiding extra work on the fast path. Make a
separate migration decision before changing auto backend or stdout defaults.
M4 should ship the concise local API guide, executable examples, and typing
improvements. M5 will promote the snapshot boundary into a stable public API
with task identities and structured events. M6 remains responsible for
adaptive responsiveness and hot-loop optimization.
