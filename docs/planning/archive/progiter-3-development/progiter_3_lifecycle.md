# ProgIter 3: initial lifecycle contract and baseline

**Historical M0/M1 report.** The backend-specific limitations below describe
that tranche; see [M2 shared engine](progiter_3_shared_engine.md) for current
backend semantics and validation.

This is the first implementation tranche of [the roadmap](progiter_3_roadmap.md).
It specifies the measuring `ProgIter` behavior, records the initial baseline,
and describes the intentional compatibility changes. The standalone and plain
manager paths implement this contract. Rich and the disabled manager still have
separate implementations; this is not a claim that M2 is complete.

## Run lifecycle

A run has one observed outcome, exposed as `prog.status`. A known total is not
a completion signal. A task may reach its declared total and then fail, or its
source may be exhausted before the declared total is reached.

| Current state | Operation | Result |
| --- | --- | --- |
| `created` | `begin()`, first manual update, first consumed item, or `refresh()` | `running` |
| `created` | `close()` / `end()` | `closed`, without starting or displaying |
| `running` | repeated `begin()` | no change |
| `running` | actual iterable exhaustion | `completed`, retaining the actual count |
| `running`, manual | normal `end()` / `close()` / context exit | `completed` if total is unknown or count >= total; otherwise `closed` |
| `running`, iterable | explicit `close()` / `end()` or context exit before observed exhaustion | `closed` |
| `running` | generator close / `GeneratorExit` | `closed` |
| `running` | observed `KeyboardInterrupt` | `cancelled` |
| `running` | other observed exception | `failed` |
| terminal | repeated `end()` / `close()` / `refresh()` | no change or additional automatic output |
| terminal | `begin()`, `update()`, new consumption | error directing the caller to `reset()` |
| terminal or idle manual | `reset()` | `created`, new clock and estimator history |

A reset of a running manual task first closes the old run. Reset is rejected
while an iterator is active, including a retained iterator that has not been
unwound after the task was closed. Reset does not rewind a source iterator.
It retains the configured initial count, current total (unless a new one is
provided), display configuration, and restores the originally configured
frequency. As at construction, an unknown total can be inferred from a sized
source. A running caller may assign `total = None` to indicate an unknown
remaining total; a negative total is also treated as unknown by the legacy API.

The flags `started` and `finished` remain for compatibility. A task closed before
starting has `started=False`, `finished=True`. Disabled standalone iteration
returns the underlying iterator; it intentionally does not track progress or
lifecycle. `update()`, `refresh()`, `begin()`, and `close()` on a disabled task
do not sample the clock or emit output. Silent measurement is a separate future
capability, not a synonym for disabled iteration.

There is no automatic pausing, background thread, or synchronization in this
tranche. `paused` is reserved for a later design, not an implemented status.

## Counting and observation

The iterable API counts **items yielded**, not items whose processing is known
to have completed. `n` includes the configured initial offset. Count increments
from explicit `step()`/`update()` calls are additive even during iteration.
Manual mode counts explicit reported work. Use integer counts; negative manual
increments remain available as corrections. Fractional work and richer accounting
(e.g. skipped items) are not specified in this tranche.

```python
from progiter import ProgIter

# Count items delivered by the iterator. Context makes early exit deterministic.
with ProgIter(range(10), desc='Read') as prog:
    for item in prog:
        if item == 2:
            break
assert prog.status == 'closed'
assert prog.n == 3

# Count confirmed completed work instead.
with ProgIter(total=10, desc='Work') as prog:
    for item in range(10):
        # process(item)
        prog.update()
assert prog.status == 'completed'
assert prog.n == 10
```

The wrapper cannot observe an exception raised in the caller's loop body unless
the caller uses a context manager (or otherwise reports it). A bare `break` on
a retained iterator does not notify the wrapper of termination; use a context,
`prog.close()`, or close the actual iterator. If a retained iterator is resumed
after its progress task has been closed, it stops without pulling another item.
Closing a never-started generator cannot run its body, so the `ProgIter` object
itself must be closed to record an unstarted closure. ProgIter does not assume
ownership of arbitrary source resources and does not close the underlying source
on behalf of its caller. Only one active consuming iterator per measuring task
is allowed. These rules do not make shared-object access thread-safe.

A context failure, source failure, or interruption preserves the original
exception even if renderer cleanup fails. On Python >= 3.11 a cleanup error can
be attached as an exception note. Normal legacy completion preserves the original
text format; abnormal termination adds `[closed]`, `[cancelled]`, or `[failed]`.
The existing format is not a versioned event protocol. Explicit terminal events
and sparse captured output belong to M3/M5.

Rates use the existing estimator and observation policy. ETA is unknown for
unknown totals, nonpositive observed rates, abnormal termination, or an exhausted
source that delivered less than its declared total. For an otherwise valid task
whose count meets or exceeds its total, remaining time is zero. Actual counts
are never clamped to total. Final elapsed time includes time since the last count
update; the recent rate remains the last observed count-based rate when no new
count sample is available. Changes to total and formatting configuration invalidate
the cached text template at the next display. The adaptive scheduler itself is
not redesigned here.

## Initial compatibility inventory

This inventory is based on the supplied 2.1.0 development source and the initial
plain-engine changes; it is not a claim of full tqdm conformance.

| Surface | Standalone / plain manager | Rich / disabled manager (unchanged in this tranche) |
| --- | --- | --- |
| `iterable`, `desc`, `total`, `initial`, `begin`, `end`, `start`, `stop`, `update`, `step` | Supported | Present, independent implementation and accounting |
| Context management on progress instance | Supported, including exception cleanup | Missing |
| `status`, `n`, `reset`, `refresh`, `close`, `set_description`, `set_description_str` | Supported | Missing |
| `set_extra`, `set_postfix_str` | Supported (plain extra can be callable) | String-oriented implementation |
| `set_postfix` mapping / keyword API | Supported | Alias of string method, not equivalent |
| `file`, `disable`, `mininterval`, `miniters` | Compatibility aliases; `None` / zero miniters retain configured adaptive policy; positive integral miniters selects fixed frequency | Not normalized equivalently |
| `label`, `length`, `start` constructor aliases | Legacy aliases | Not normalized equivalently |
| `write`, `pos`, `unpause`, `moveto`, `clear`, `set_lock`, `get_lock` | Partial compatibility: `write` writes text, `pos=0`; other listed methods are no-ops | Missing |
| `position`, `dynamic_ncols`, `leave`, `smoothing` | Accepted but not implemented as tqdm behavior | Not equivalent; audit in M2 |
| Unknown constructor arguments | Rejected with an actionable error | Often ignored |
| Output destination, default stream, backend selection | Legacy defaults unchanged | Legacy defaults unchanged |

`verbose=0`, `enabled=False`, and `disable=True` disable standalone reporting;
a positive verbosity preset no longer overrides explicit disablement. Explicit
positive `freq` / `miniters` must be integral. An explicit reset is now required
to reuse a terminal measuring iterator; repeated `begin()` cannot accidentally
reset a running count. These are deliberate changes, not unnoticed compatibility
regressions. Backend-specific methods such as `remove` and `update_info`, manager
ownership across a reset, and downstream subclass behavior beyond the preserved
normal-exhaustion `end()` hook still need a dedicated M2 compatibility pass.

## Baseline and first implementation measurements

Source baseline: `adab5fb4392253a3d2d564d57e81e9925f853a31`.
Run the harness from the checkout root:

```bash
python dev/benchmarks/bench_overhaul.py --items 1000000 --repeat 7
```

Seven shuffled trials after one warmup per case, empty `range` loop, output to
`os.devnull`, CPython 3.13.5, x86-64 Linux. The following are median overheads in
nanoseconds per item, subtracting the bare-loop median in each run. The raw
samples and environment metadata are in
[progiter_3_initial_benchmarks.json](progiter_3_initial_benchmarks.json).

| Case | Baseline | Initial lifecycle implementation |
| --- | ---: | ---: |
| Bare loop (absolute cost) | 10.12 | 9.89 |
| ProgIter disabled | -0.23 | -0.05 |
| ProgIter default | 65.14 | 77.61 |
| ProgIter homogeneous | 64.61 | 77.83 |
| tqdm | 102.62 | 101.95 |
| Rich track | 40.70 | 40.23 |

Negative disabled overhead is measurement variability, not a speedup over bare
iteration. Lifecycle checks and additive counting have a real measured cost in
this run (~12.5 ns/item in the default case). Preserve disabled pass-through
and investigate the fast-path cost in M6, or earlier if subsequent changes add
more overhead. This is a preliminary microbenchmark, not an equal-refresh-policy
comparison or a general performance ranking. CPU affinity, frequency, and the
full competitor/workload matrix have not yet been controlled. The harness
includes tqdm and Rich when available; add other competitors and representative
body costs, latency, allocation, and emitted-byte measurements in later work.

## Test and campaign status

The initial contract tests reproduced 16 failures on the baseline source and
one adaptive-sampling failure marked strict xfail. The expanded suite on the
implementation passes 64 unit tests with one strict xfail:

```bash
python -m pytest -q -o addopts='' -p no:doctest tests
```

The existing iterator tests now use standard-library stdout capture rather than
importing xdoctest utilities, so the unit suite can run independently of the
optional doctest runner. The configured xdoctest suite remains to be run in an
environment with that dependency installed. No multi-platform CI run has been
performed in this initial tranche.

- M0: initial compatibility inventory, regression reproductions, lifecycle
  contract, and empty-loop benchmark established; the broader competitor and
  workload benchmark matrix remains open.
- M1: standalone and plain-manager lifecycle/counting foundations implemented
  and tested. Backend parity, richer accounting, and remaining compatibility
  questions are deliberately deferred to their respective milestones.
- M2: next, unify measuring state across the plain and Rich paths and define
  the disabled versus silent-measuring contract. Use the existing lifecycle
  tests as the basis for backend conformance; avoid implementing another
  independent iterator for logging.
- M3: add an explicit append-only log renderer with terminal status, stream
  policy, and bounded redundant output. Do not change the default rendering
  or stream destination without an explicit migration decision.
- M6: `test_auto_sampling_recovers_after_speed_change` is a strict expected
  failure until the scheduler handles fast-to-slow transitions. Keep it as a
  concrete performance/responsiveness regression target.
