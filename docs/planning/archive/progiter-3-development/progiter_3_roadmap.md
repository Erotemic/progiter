# ProgIter 3: Progress reporting for humans and agents

**Status:** Proposed development roadmap; not a description of implemented 3.x behavior.

**Baseline:** ProgIter 2.1.0 development tree, commit `adab5fb` (2026-12-09 source snapshot).

## 1. Mission

Make ProgIter the best general-purpose progress iterator on PyPI, and the
progress reporting library that a coding agent would choose to use even when
not explicitly instructed to add progress reporting.

Progress reporting should make software easier to observe, debug, and operate
without making the software materially harder to write or slower to run.
The same library should work for a small exploratory script, a fast numerical
loop, a long-running experiment, a batch processing pipeline, and a concurrent
application. An agent should be able to insert progress reporting correctly,
understand the resulting output, and diagnose the program's state without
learning a large framework or wasting context on cosmetic updates.

The fundamental experience must remain:

```python
from progiter import ProgIter

for item in ProgIter(items, desc='Processing'):
    process(item)
```

Advanced capabilities should be opt-in. Do not make the simple case pay for
concurrency, terminal animation, telemetry, or optional native acceleration.

### What success means

- **Correctness:** progress is honest about counts, completion, interruption,
  timing, and uncertainty, irrespective of output backend.
- **Ergonomics:** a human or a small coding model can infer common usage from
  a handful of examples. Recognizable conventions work as expected.
- **Observability:** progress output is useful both in a live terminal and in
  captured execution logs; machines can consume structured events directly.
- **Efficiency:** low iteration overhead, low startup cost, few allocations,
  and a high ratio of useful information to emitted bytes and model tokens.
- **Composability:** nested, asynchronous, and concurrent tasks use the same
  measurement and lifecycle semantics as a simple loop.
- **Portability:** no mandatory runtime dependencies and no background threads
  by default; pure Python is a first-class implementation.

Do not claim superiority merely because a feature exists. Compare against
alternatives with reproducible measurements and realistic tasks.

## 2. Current state and reasons for change

The current development tree identifies itself as 2.1.0; its changelog lists
2.0.0 as released on 2023-06-11. The package currently supports Python >=3.10,
ships `py.typed`, and exports `ProgIter` and `ProgressManager`.

| Area | Existing implementation | Consequence |
| --- | --- | --- |
| Public iterator | `progiter/progiter.py`: `ProgIter`, `_TQDMCompat`, `_BackwardsCompat` | Preserve useful public conventions and legacy aliases. |
| Lifecycle | `begin`, `end`, `step`, `_iterate`, context manager and compatibility methods | Initialization, termination, and reset need a single explicit contract. |
| Scheduling | `_homogeneous_check`, `_adjust_frequency`, `_measure_time` | The initial five-iteration heuristic commits to a fast or slow path; later workload changes can delay updates. |
| Presentation | `format_message*`, `display_message`, stream helpers | Measurement and rendering are coupled. |
| Managers | `ManagedProgIter`, `RichProgIter`, `_NullProgIter`, `ProgressManager` in `manager.py` | Independent iterator implementations create semantic and API drift. |
| Auto backend | `ProgressManager(backend='auto')` with `auto_policy` | The existing default may select Rich based on availability; TTY-aware policy is already available as an option. |
| Validation | `tests/test_progiter.py`, `tests/test_manager.py`, `tests/test_import.py`, xdoctests | Extend existing coverage with precise behavioral assertions. |
| Performance | `dev/benchmarks/{benchmark,benchmark2,bench_check}.py` | Consolidate into a repeatable comparative benchmark harness. |

The initial design discussion identified the following regression candidates.
Some were reproduced in preliminary probes; preserve the exact reproductions as
executable tests before changing their semantics. Do not assume every historical
behavior is a bug until the public contract is specified.

- Manual `update()` / `step()` and `close()` before `begin()`.
- Closing an iterator after partial consumption; `break` and retained iterators.
- Failure inside a context manager (the current `__exit__` returns without
  calling `end()` on an exception).
- `reset()` after completion and repeated `begin()` / `end()` calls.
- Dynamic totals and invalidation of cached presentation fields.
- Premature termination misleadingly reporting zero ETA.
- Interactions between `enabled`, `verbose`, and compatibility arguments such as
  `disable` and `miniters=None`.
- Nested plain managers changing display configuration after message caching.
- A workload that starts with cheap iterations, then becomes expensive after
  adaptive measurement frequency has grown.
- Differences in the methods and accounting provided by plain, Rich, and null
  backends.

Retain the good parts of the existing library: simple installation, synchronous
execution, the specialized hot loop, configurable measurement frequency,
legacy text output, optional Rich support, and compatibility with common tqdm
usage. This is an evolutionary overhaul with deliberate migration boundaries,
not a wholesale rewrite for its own sake.

## 3. Design for LLMs as authors, operators, and maintainers

There are three distinct consumers to optimize for:

1. **Author:** an agent writing a script should know how to add progress using
   predictable methods and minimal setup.
2. **Operator:** an agent executing a program should be able to tell whether it
   started, advanced, stopped, or failed, without reconstructing a terminal
   display from hundreds of carriage returns.
3. **Maintainer:** an agent editing existing code should be able to inspect
   signatures, types, tests, and documentation locally and make a correct change.

Do not build special behavior for particular model vendors or guess whether a
human or LLM is reading output. Select rendering based on output capabilities
and explicit configuration. Make the ordinary API and ordinary captured logs
excellent for both audiences.

### 3.1 Common API: recognizable, small, and predictable

The following examples represent the desired common interface. Some already
work; others express 3.x targets and must not be documented as supported until
covered by tests.

```python
from progiter import ProgIter, ProgressManager

# Iterable mode: no additional machinery.
for item in ProgIter(items, desc='Processing'):
    process(item)

# Manual mode: the context manages task lifetime.
with ProgIter(total=100, desc='Downloading') as prog:
    prog.update(10)
    prog.update(90)

# Streaming / unknown total: no fake percentage or ETA.
for item in ProgIter(stream, desc='Receiving'):
    process(item)

# Additional diagnostic information.
with ProgIter(total=len(items), desc='Indexing') as prog:
    for item in items:
        process(item)
        prog.update()
        prog.set_postfix(errors=errors, cached=cached)

# Multiple tasks: same ProgIter semantics as the standalone API.
with ProgressManager() as pm:
    for batch in pm.progiter(batches, desc='Batches'):
        for item in pm.progiter(batch, desc='Items'):
            process(item)
```

Prefer existing `ProgIter` names and established tqdm conventions (`desc`,
`total`, `initial`, `update`, `set_description`, `set_postfix`, `refresh`,
`close`, `reset`). Keep legacy `step`, `begin`, `end`, and other documented
aliases where their meaning can be preserved. Do not introduce synonyms merely
to appear compatible. Maintain a compatibility matrix that identifies supported,
partially supported, and intentionally unsupported tqdm behavior.

Make manual updates usable without a separately remembered initialization call.
A constructor or first update must leave the object in a valid state; starting
and closing must be safe and idempotent. Prefer explicit typed signatures and
`ProgIter[T]`-style typing for iterable items. No silent swallowing of misspelled
keyword arguments in the new API. Compatibility aliases should be normalized in
one place, with explicit conflict handling and helpful errors.

Examples should be executable and demonstrate the right resource lifetime, not
just the shortest possible syntax. Avoid exposing low-level scheduling knobs
in routine examples. Avoid forcing users to understand the manager or renderer
when they need only one iterator.

### 3.2 Discovery and local documentation

Ship a concise API guide in the installed distribution, generated from or tested
against the authoritative public documentation. An agent should not need web
access to learn ordinary usage.

Proposed entry points:

```bash
python -m progiter --help
python -m progiter --examples
```

Keep CLI help short and provide focused examples for iterable, manual, nested,
async, and captured-output use as those features become available. The CLI is
an optional discovery surface, not another implementation of the engine.

The README should show the standard usage in its first screen and explain why
ProgIter is preferable for scripts whose output is captured. Provide complete
signatures, clear defaults, parameter units, return types, and lifecycle
semantics. Explain limitations and failure cases, including what a progress
iterator cannot observe. Keep `help(ProgIter)`, type stubs / annotations, and
published docs consistent. Consider a small `llms.txt` pointing at concise
reference pages, but do not make it the only discoverability mechanism.

All published examples should be exercised by xdoctest or an equivalent
executable documentation check. Test the installed wheel as well as the source
tree, including access to its bundled examples. Documentation should not promise
unimplemented roadmap features.

## 4. Architecture: one measurement engine, multiple consumers

```text
                     Public ProgIter API
                 ProgressManager / adapters
                             |
                   Shared task accounting
                lifecycle, counts, relationships
                             |
                 Scheduler + rate estimator
                             |
                 Immutable snapshot / events
                             |
             +-------+-------+-------+-------+
             |       |       |       |       |
           legacy  log   terminal   Rich   JSONL
                        (native)             |
                             other consumers later
```

The engine knows nothing about terminal width, Rich, notebook widgets, or JSON
encoding. Renderers do not independently infer counts, rates, ETA, or task
completion. They receive snapshots and lifecycle events and decide how to
present them. The null renderer is a consumer too; it does not need a separate
public iterator implementation.

These are conceptual boundaries, not a requirement to introduce a large class
hierarchy or a module for every box. Introduce abstractions with real consumers
and keep the hot path specialized.

| Component (provisional name) | Responsibility |
| --- | --- |
| `ProgIter` | Stable user-facing iterator and manual API; argument normalization. |
| `ProgressState` | Mutable task accounting, lifecycle, clocks, and invariants. |
| `ProgressSnapshot` | Immutable, inspectable measurement at an observed instant. |
| `RefreshPolicy` | Clock-check scheduling and emission decisions; separate concerns internally. |
| `RateEstimator` | Throughput and remaining-time estimates from observations. |
| `ProgressManager` | Ownership and coordination of tasks and output destinations. |
| Renderer protocol | Consumes snapshots/events, owns formatting and display cleanup. |

Prefer a minimal internal protocol before committing to a public plugin API.
Two independent real consumers (e.g. log and JSONL) should validate the shared
snapshot/event boundary. Preserve the public package import paths during
refactoring. Do not require a manager for standalone iteration.

### 4.1 Hot path

Avoid a chain of dynamic dispatches, locks, timestamp calls, and temporary
snapshots for every item. The fast path may cache local state, inline count
updates, or specialize iterator loops. At observation points it reconciles
state and uses the shared engine. Specify what is observable between these
points, including snapshot calls made from inside the user's loop body.

Keep two concepts distinct:

- **Disabled:** a true pass-through, with no reporting or timing overhead where
  possible. Its accounting guarantees must be explicit; do not promise
  continuously accurate counts on an uninstrumented iterable.
- **Null renderer / silent measurement:** records normal state while emitting no
  output. Useful for structured statistics, testing, and callers who do not
  want terminal presentation.

Existing `enabled=False`, `verbose=0`, `disable=True`, and manager `backend='none'`
semantics require compatibility tests before deciding how each maps to these
concepts. Returning the underlying iterator in disabled mode should remain a
performance goal. Never silently switch a disabled task into active reporting.

### 4.2 Lifecycle and counting contract

Proposed states: `created`, `running`, `paused`, `completed`, `cancelled`,
`failed`. Consider a neutral `closed` / incomplete outcome if the implementation
cannot truthfully distinguish cancellation from ordinary early closure. Finalize
names and transition rules in the initial specification milestone.

- Start, successful exhaustion, explicit completion, close, failure, pause,
  resume, and reset have defined transitions. Every terminal transition emits at
  most one final event. Repeated close does not duplicate output.
- A known total is an estimate or a declared amount of work, not proof of
  successful completion. A task reaching its total may still be running or fail.
  An exhausted source may produce fewer or more items than expected.
- Preserve actual counts; do not fill in missing work to reach 100%. Define
  behavior for zero totals, nonzero initial counts, changing totals, overshoot,
  unknown totals, and negative or fractional increments. Start with integer
  counts unless a concrete fractional-work consumer justifies widening the API.
- Distinguish items yielded from work confirmed complete. Iterable progress
  cannot generally know whether the caller processed the last yielded item,
  particularly after an exception or `break`. Specify the counting convention,
  and offer manual mode when exact completed-work accounting is needed.
- Generator close, iterator exceptions, and context-manager failures should
  finalize when observed; a bare `break` on a retained Python iterator cannot
  guarantee immediate cleanup. Do not depend on garbage collection timing.
  Document context-managed iteration for deterministic cleanup.
- A progress-rendering cleanup failure must not mask an original application
  exception. Cancellation and `KeyboardInterrupt` must not look like success.
- Reset starts a new run with consistent counters, clocks, estimator history,
  scheduler, formatting, and event identity. Establish rules for reusing an
  iterator and for preventing simultaneous consumption of one task.
- Unknown ETA remains unknown; cancellation or failure does not imply a zero
  remaining time. Zero ETA is meaningful only when no remaining work is expected.

Write table-driven transition tests and state-machine tests before implementing
major changes. Use the same tests across all measuring backends.

## 5. Timing, scheduling, and estimation

Use an injectable monotonic clock, already supported by the existing `timer`
argument. Keep wall-clock timestamps separate from elapsed durations. Never
sleep or introduce a timer thread in ordinary synchronous iteration.

Distinguish four costs: counting iterations, sampling the clock, updating
statistical estimates, and rendering output. They need not share a frequency.

Replace the one-time homogeneous classification with an adaptive policy capable
of recovering from abrupt workload changes. Investigate bounded measurement
batches, periodic resampling, and fast/slow path transitions. Measure both the
overhead and responsiveness of any policy; do not choose a fixed batch size
without evidence. Preserve explicit fixed-frequency / homogeneous modes for
callers who know their workload, with documented consequences.

**Fundamental limit:** a synchronous iterator cannot promise a wall-clock
refresh deadline while user code or the underlying iterator is blocked. A large
sampling batch can also hide a change in workload. A configurable maximum
iteration gap can bound work between checks, not elapsed time. Frequent clock
checks, cooperative `refresh()` / polling, or an explicitly enabled background
mechanism are different tradeoffs. Make this limitation clear in API help and
configuration descriptions.

Initially compare the existing rolling estimator, cumulative throughput, and a
time-aware exponential moving average. Derive ETA only from valid remaining
work and a defensible positive rate. Report both cumulative and recent rate if
useful; define startup and idle behavior. Paused time, active time, skipped work,
initial offsets, and changing totals require explicit accounting rules. Do not
introduce a complicated predictor without demonstrable improvement.

Build a deterministic workload simulator with a fake clock. Include constant,
noisy, accelerating, decelerating, bursty, idle, and multiphase workloads.
Measure rate bias, ETA absolute error at defined checkpoints, estimate coverage
(where ETA is available), maximum observation latency, and recovery after change
points. Avoid metrics that divide by zero near completion. Measure responsiveness
against actual observation opportunities, not a promise the synchronous API
cannot satisfy.

## 6. Output as an interface

### 6.1 Rendering policies

| Mode (proposed) | Behavior |
| --- | --- |
| `auto` | Select a conservative rendering policy based on stream capabilities. |
| `terminal` | Live terminal display, width-aware, Unicode-aware, optional color. |
| `log` | Sparse, append-only, readable records; no cursor control. |
| `jsonl` | One versioned structured event per line. |
| `legacy` | Existing ProgIter text formatting and compatible behavior. |

Explicit optional Rich rendering should remain available. Decide how to map
existing manager `backend` names to rendering choices rather than create two
competing public ways to configure the same thing. The names above are proposed,
not existing keyword arguments.

Do not automatically choose Rich merely because it is installed. Automatic
selection should not introduce a thread, change core semantics, or surprise a
program that redirects output. Recognize non-TTY streams, limited terminals,
CI, Unicode encoding, color preferences, and unavailable terminal width.
Explicit configuration should work when capability detection is insufficient
(e.g. a PTY used by an agent harness). A native terminal renderer must be
optional relative to the core; richer widgets and notebooks come later.

The library historically defaults to stdout. Decide migration for any change
in destination rather than silently moving logs to stderr. A separate stream
for reporting should be easy to specify; command-line tools should preserve
stdout for application data. Capture and machine-readable modes must never emit
ANSI escapes or carriage-return redraws. Do not close caller-owned streams.

### 6.2 Sparse logs for coding agents and batch execution

A typical desired log (illustrative, not a fixed format specification):

```text
Index images: started, total=10000
Index images: 24% (2400/10000), ETA=91s
Index images: 68% (6800/10000), ETA=38s
Index images: completed 10000/10000 in 119s
```

A long-running task may instead emit:

```text
Benchmark: running, 120/500, elapsed=24m, ETA=76m
Benchmark: running, 120/500, no progress observed for 2m
Benchmark: running, 121/500, elapsed=27m, ETA=81m
```

A noninteractive log should communicate state changes rather than redraw a bar.
Report task start, informative progress milestones, meaningful changes in ETA
or status, periodic observations during long operations when possible, and a
final outcome. Suppress redundant updates; always make terminal outcomes visible
when reporting is enabled. Very short tasks and high fan-out child tasks may
need configurable start/end coalescing to avoid flooding logs. Preserve final
failure information even under an output budget.

Make the policy explicit and testable. For example, combine a minimum emission
interval with percentage milestones (when total is known), count deltas (when
unknown), material ETA changes, and a maximum desired interval between
observations. Bound message length and sanitize line breaks/control characters
in descriptions and metadata. Do not log individual item values by default.
Avoid emitting arbitrary exception details or application data automatically.
Respect explicit fields and allow callers to choose how much detail to show.

Do not confuse **no progress observed** with a stalled or dead process. A
heartbeat only describes the reporting process's liveness at the observation
instant. Background refresh, if added, must be opt-in, have deterministic
shutdown, and avoid interfering with fork or process lifecycle. It must not
invent completed work. It cannot guarantee visibility through a blocked pipe.

Optimize for information per token as well as information per byte. Measure
how many lines and tokens a model receives for representative captured logs,
including nested tasks, frequent updates, and long idle periods. Compare the
same workload and information requirements across competitors.

### 6.3 Environment-level configuration

Agents and supervisors should be able to set reporting policy without modifying
the Python program. Proposed initial variables:

```bash
PROGITER_MODE=log
PROGITER_MIN_INTERVAL=10
PROGITER_MAX_INTERVAL=60
PROGITER_COLOR=never
PROGITER_DISABLE=1
```

Interval units are seconds. `MAX_INTERVAL` is a desired maximum reporting gap
when the policy gets an observation opportunity, not a synchronous wall-clock
guarantee. Establish documented precedence among explicit task arguments,
manager defaults, environment variables, and library defaults. Suggested order:
explicit task arguments > explicit manager configuration > environment > defaults.
Whether an administrative global-disable policy overrides explicit enabling is
an open decision; avoid ambiguous combinations of `enabled`, `disable`, and
`verbose`.

Distinguish omitted values from values explicitly set to their default (using
an internal sentinel if needed). Parse environment variables consistently with
clear validation, including booleans, finite durations, and invalid mode names.
Avoid reading environment variables in the hot loop. Test configuration in fresh
processes. Document how to force captured-output mode even under a PTY, disable
reporting in benchmarks, and opt into JSONL without modifying application code.

### 6.4 Structured snapshots and events

Proposed `prog.snapshot()` returns an immutable snapshot, with a documented
observation time and freshness. A snapshot should not implicitly render. Offer
a cheap cached snapshot if necessary; distinguish it from a fresh measurement.

Illustrative JSONL progress event:

```json
{"schema_version":1,"event":"progress","task_id":"benchmark","parent_id":null,"status":"running","completed":120,"total":500,"elapsed":1440.0,"rate":0.0833,"eta":4560.0,"seconds_since_progress":2.1}
```

The eventual schema should specify task/run IDs, parent IDs, event sequencing,
status, counts and units, total, timing, rate, ETA, last observed progress, and
optional caller-supplied metadata. Use seconds consistently; missing or unknown
numerics are JSON `null`, never NaN/Infinity. Use explicit status for failure or
cancellation; a partial count is not a substitute for a lifecycle event. Define
how the counting convention is represented if iterable and manual mode differ.

Emit start, progress, and terminal events first; add pause/resume or metadata
change events only with real consumers. Include schema versioning and stable
identity across events. A reset should not make two runs indistinguishable.
Serialize complete records to a dedicated stream or sink; document interleaving
with unrelated application logs and avoid silently swallowing sink errors.
Provide an in-memory event consumer for tests. Do not make a telemetry service,
network connection, or third-party SDK part of the default library.

## 7. Multiple tasks and integration

Build on `ProgressManager`, not a second progress framework. Managers should
coordinate task ownership, nested relationships, output ordering, and cleanup.
The same public iterator contract applies whether created directly or via
`pm.progiter(...)`. A parent/child relationship does not automatically imply
that child counts can be summed: aggregation must use explicit units and weights.

Prioritize integration in this order:

1. Robust single-task behavior and multiple/nested tasks with shared output.
2. Logging and safe writes: a way to write messages without damaging the live
   display; avoid global logging or stdout monkeypatching by default.
3. Thread-safe manual updates, with opt-in synchronization and renderer ownership
   semantics. Do not put a lock on every single-threaded iteration by default.
4. Async iterable support, preserving cancellation and exception propagation.
5. `concurrent.futures` / multiprocessing helpers: parent-owned rendering and
   bounded progress reporting; document when counts mean submitted, finished,
   succeeded, or delivered results. Exercise process spawn and fork where
   supported. Workers must not inherit and contend for a live renderer.
6. File/stream byte progress, unit scaling, and optional pipeline CLI.
7. Notebook widgets and other external renderer integrations.

Illustrative future interfaces (not final API commitments):

```python
async for item in ProgIter(async_source, desc='Receiving'):
    await process(item)

with ProgressManager() as pm:
    results = list(pm.map(process_image, images, executor='process',
                          max_workers=8, desc='Processing images'))
```

Design executor helpers around existing standard-library executors and concrete
use cases before adding convenience APIs. Do not create a general scheduler,
worker pool, distributed task system, or agent framework as part of ProgIter.

## 8. Evaluation and benchmarking

### 8.1 Competitive baseline

Compare against released ProgIter, current tqdm, Rich, progressbar2,
alive-progress, and Enlighten, where each supports the operation being tested.
These libraries offer different combinations of ecosystem familiarity, terminal
presentation, refresh strategies, and speed. Do not claim identical semantics
for modes that are not comparable. Pin and record actual versions, environment,
platform, Python build, CPU, output destination, sampling configuration, and
refresh behavior. Record unsupported cases explicitly instead of substituting
an unrelated benchmark. Distinguish maintainer-reported performance from
independent measurements.

Extend `dev/benchmarks/` with a reproducible command-line harness and machine-
readable results. Include a bare-loop baseline. Run warmups and repeated samples,
report medians and spread, and measure enabled/disabled paths separately. Avoid
using strict nanosecond thresholds as ordinary CI unit tests; use reference
machines and statistically meaningful regression checks.

| Dimension | Cases |
| --- | --- |
| Iterables | range, list, generators, unknown-length streams |
| Loop cost | empty, cheap, moderate, expensive, abrupt phase changes |
| API | iterable, manual, disabled, silent measurement |
| Output | null sink, redirected file/pipe, interactive PTY, JSONL |
| Scheduling | comparable emission intervals, explicit homogeneous modes |
| Scale | one task, nested tasks, many tasks, concurrent updates |
| Runtime | supported CPython versions, other runtimes as practical |

Measure per-item overhead over the bare loop, startup/import time, allocations,
peak memory, CPU consumption, thread counts, observation and rendering latency,
ETA accuracy, output bytes/lines/tokens, and scaling cost per task. Separate
iteration-only cost from real rendering cost. A library that does less work in
one benchmark is not necessarily faster at equivalent reporting quality.

Initial stretch goals on a documented reference machine:

| Metric | Proposed goal |
| --- | --- |
| Disabled iteration | Statistically indistinguishable from bare iteration |
| Pure Python fast path | <=25 ns/item overhead in a favorable tight loop |
| Optional native fast path | <=5 ns/item overhead if feasible and useful |
| Cold import | <=5 ms, excluding interpreter startup; define methodology |
| Mandatory runtime dependencies | 0 |
| Background threads by default | 0 |

These are aspirational targets, not measured results or release guarantees.
Revise numerical targets after establishing repeatable baselines. Never sacrifice
honest reporting or Python iterator semantics simply to improve a microbenchmark.

Only investigate native acceleration once the shared Python engine and benchmark
suite are mature. Compare C, Cython, or Rust if there is a concrete measured
benefit. Preserve generator semantics, exceptions, partial consumption, and
observable state. The ordinary package must remain installable without a
compiler, and the pure Python fallback must receive the same behavioral tests.

The native target is cp310-abi3, with lazy loading and no additional mandatory
runtime dependencies. Prefer Rust for the maintained binary implementation,
subject to correctness, footprint, first-use cost and performance qualification;
retain C as a developer reference. M10b measures stripped C against the same
Rust FFI algorithm with lean dependencies and compiler profiles. See
[the footprint experiment](progiter_3_rust_footprint.md). M10c isolates the
contribution of the Rust target standard library with a controlled
[minimal-runtime experiment](progiter_3_rust_minimal_runtime.md). Do not publish
or switch production implementations before the qualification gates are met.

### 8.2 Direct LLM usability evaluation

Do not equate model-friendly design with marketing or the presence of an
`llms.txt` file. Evaluate it empirically.

Construct a small versioned corpus of realistic tasks with executable oracles:
add progress to a loop; manually report downloads; handle unknown totals; show
errors and cache counts; fix early termination; report nested tasks; configure
captured logs; consume a JSONL event stream; later, add async/executor progress.
Include prompts where adding progress is optional, to evaluate whether an agent
chooses a useful library without being explicitly told to use it. Keep these
adoption prompts separate from API-conformance prompts.

Test documentation conditions: package name only, installed signatures/docstrings,
compact reference, and source access. Compare ProgIter with tqdm or other
appropriate libraries; account for their different representation in model
training data. Include both capable hosted models and smaller local models,
with repeated trials and recorded exact model version, inference configuration,
context limits, prompts, available tools, and random seeds where supported.
Do not assume a seed makes hosted generation deterministic.

Measure:

- First-attempt executable correctness and preservation of original behavior.
- Invalid API calls, retries, tool usage, documentation lookups, and generated
  code size; record failure categories rather than only pass/fail.
- Adoption rate when library choice is open and reporting is appropriate.
- Ability to identify running/completed/failed/cancelled/unknown outcomes from
  captured output and structured events; count false declarations of a stall.
- Emitted bytes and token counts under fixed, named tokenizers; report the tradeoff
  against useful information retained, not just shorter output.

Use deterministic unit-test oracles wherever possible. Keep model judgments
separate from executable correctness. Store prompts, scripts, scores, and
sanitized fixtures so changes can be reproduced and reviewed. Model evaluation
should be a development benchmark, not a network-dependent requirement for
ordinary test runs. Maintain a held-out task set to discourage overfitting the
API documentation to specific prompts.

## 9. Implementation campaign

Use small, independently reviewable changes. Each phase should leave the library
usable and existing compatibility constraints either satisfied or explicitly
tracked. Avoid a long-lived parallel implementation of the entire library.

| Milestone | Priority | Deliverable and exit criterion |
| --- | --- | --- |
| M0: Baseline | P0 | Public compatibility inventory, regression reproductions, documented lifecycle contract, reproducible benchmark harness; capture results before refactoring. |
| M1: Lifecycle | P0 | Correct initialization, counting, partial termination, exception cleanup, reset, and total changes; transition tests pass. |
| M2: Shared engine | P0 | Standalone, plain-managed, Rich, and null measuring paths share state and public semantics; conformance tests pass; disabled fast path preserved. |
| M3: Agent-friendly logging | P0 | Sparse append-only output, TTY selection, readable lifecycle outcomes, configuration precedence; PTY and pipe tests and output-budget benchmarks. |
| M4: Discoverability | P0 | Compact local API guide, typed signatures, tested README/examples and wheel docs; initial LLM evaluation corpus and baseline. |
| M5: Snapshots/events | P1 | Immutable measurements and versioned JSONL; sink tests, identity, serialization and status semantics. The internal snapshot boundary should already exist in M2. |
| M6: Scheduling and performance | P1 | Adaptive sampling, workload simulator, estimator comparisons, hot-path optimizations; measured overhead/responsiveness improvements. |
| M7: Composition | P1/P2 | Robust manager nesting, safe logging, optional synchronized updates, async and executor integration; real integration tests. |
| M7c: API consolidation | P0 | Canonical context-free usage, configured execution adapter, unified mode selector, ordered exceptions, compositional usability fixtures; see `progiter_3_api_consolidation.md`. |
| M8: Presentation | P2 | Width-aware dependency-free terminal renderer, readable durations, IEC byte units, safe single-line fields, explicit terminal outcomes; see `progiter_3_terminal.md`. Notebook and background refresh remain optional future work. |
| M9a: Performance investigation | P1 | Repeatable workload matrix, paired timings, pure-Python and developer-only native candidates, deterministic parity checks; see `progiter_3_performance.md`. |
| M9b: Acceleration integration | P3 | Optional lazily loaded native kernel and slotted Python fallback; measure startup and first-use costs separately. Pilot integration in `progiter_3_native_integration.md`; wheel rollout gated on cross-platform evidence. Not required for 3.0. |
| M9c/d: Native qualification | P3 | All native code targets CPython 3.10 stable ABI; one cp310-abi3 wheel per platform/architecture. Require symbol audit, installed same-wheel parity across supported Python minors, startup and throughput evidence. Free-threaded Python uses the fallback pending separate abi3t qualification. See `progiter_3_stable_abi.md`. |
| M10d: Maintained native wheel | P3 | Prefer the qualified speed-profile no_std Rust kernel; pin the dependency graph and FFI source identity, keep C as an independent reference, and qualify installed wheels before publishing. Linux opt-in; pure Python remains default. See `progiter_3_rust_qualification.md`. |
| M10: Release | P0 gate | Migration guide, compatibility and benchmark reports, executable documentation, packaging verification, and release candidate. |

M0-M4 establish the first compelling improvement for agents. The sequence is a
proposal, not a commitment to ship every P2/P3 feature in 3.0. Prefer a coherent
3.0 with correct core behavior, excellent captured output, and discoverable
APIs to delaying release for animations, widgets, or native acceleration.

### Test policy

Use the existing test infrastructure. Add deterministic fake-clock tests,
parameterized backend conformance, lifecycle state-machine/property tests,
subprocess and PTY integration tests, and targeted concurrency tests as features
land. Test failure and interruption paths as rigorously as successful ones.
Assert outcomes, counts, events, and stream behavior, rather than merely that
execution does not crash. Preserve existing tests and document intentionally
changed expectations. Optional dependency tests should cover installation both
with and without Rich. Test the supported Python versions and major operating
systems in CI; avoid expensive real sleeps where a fake clock suffices.

### Release and compatibility

- Consider releasing appropriate outstanding 2.x bug fixes separately before
  the 3.x default-policy changes. Confirm actual publication state before
  choosing version numbers.
- Keep `from progiter import ProgIter, ProgressManager` stable and preserve
  reasonable compatibility with ubelt and existing tqdm-style callers. Inspect
  downstream usages rather than assuming the package's own tests cover them.
- Introduce new rendering modes explicitly before changing default output.
  Provide an opt-in or compatibility setting for the old output format, existing
  stream defaults, and historical auto-backend behavior as necessary.
- Document intentional breaking changes, deprecated arguments, and altered
  lifecycle semantics. Do not silently ignore unsupported arguments.
- Update README, package metadata, documentation, and release notes together.
  Preserve no mandatory runtime dependencies and supported pure Python builds.
  Validate source and wheel installations from a clean environment.

Proposed positioning:

> ProgIter: fast, composable progress reporting for Python. Zero dependencies
> and no background threads by default. From a single loop to concurrent
> applications, with output that works for humans and coding agents.

## 10. Decisions to resolve before stabilizing the 3.x API

These questions should have explicit answers in the behavioral specification;
resolve them based on existing usage, Python semantics, and executable tests.
They are not a reason to block baseline work.

- What precisely does an iterable count at yield, resume, exhaustion, close, and
  exception boundaries? What outcome is inferred on normal early closure?
- How should disabled pass-through and silent measuring mode map to existing
  flags and manager backends? What information does a disabled snapshot expose?
- How should `begin`, `end`, `close`, `reset`, and explicit completion differ?
  Can an exhausted iterator be reused without reset?
- How are unknown/dynamic totals, overshoot, skipped work, initial offsets, and
  rates defined? Which quantity is the denominator of ETA?
- Which compatibility options are supported exactly, approximated, deprecated,
  or rejected? Which old output formats and destination defaults are retained?
- How do environment defaults, manager policy, and explicit options interact?
  Does an environment-level disable have override authority?
- What is the minimum stable snapshot and event schema? What is internal until
  multiple consumers justify a public extension interface?
- What are the default log emission thresholds and acceptable context budget?
  How do nested tasks share the budget without concealing failures?
- What synchronization guarantees do standalone and managed tasks provide, and
  what operations require explicit opt-in or a manager?

## 11. First implementation task

Start with M0. Reproduce and commit the lifecycle and adaptive-sampling failure
cases, capture an API compatibility matrix, specify the state transitions and
counting convention, and record comparable baseline benchmarks. Then implement
M1 and M2 incrementally against these tests. Establish the internal snapshot
boundary early so the captured-log and JSONL work can reuse it rather than
create another progress engine.

The first meaningful result is not a new animation or a performance claim.
It is a progress iterator whose behavior is predictable enough for an agent to
use confidently, whose output is useful in a captured log, and whose correctness
and cost can be measured. Build everything else on that foundation.
