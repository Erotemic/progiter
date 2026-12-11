# M14 completion plan: competitive performance, reporting quality and agents

Status: proposed work and acceptance criteria, 2026-12-10. This document is
planning only; new competitor adapters and experiments have not been run.
See [the active roadmap](roadmap.md) and [release readiness](release_readiness.md).
The initial M14 overlay provides `dev/benchmarks/bench_release.py`,
`agent_campaign.py`, `tests/test_release_benchmark_tools.py`, and
`docs/evaluation.md`. Extend those rather than creating another parallel
benchmark framework. Benchmark-only dependencies must not become package
runtime requirements or mandatory ordinary CI dependencies.

## 1. Evidence inventory

The user supplied the following screening medians on toothbrush (CPython
3.13.13 developer environment). Machine was under load. The values are
observations, not evidence of a confirmed regression or universal ranking.
The transcript contains no complete raw trial report, scheduling/frequency
measurements, or pinned competitor versions; recover these from the local
`release.json` and record its SHA-256 if available. Do not synthesize missing
samples or claim confidence bounds from these summary values.

| Variant | Generator arithmetic | Generator empty | List arithmetic | List empty | Range arithmetic | Range empty |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ProgIter 3 C reference | 40.58 | 37.97 | 36.63 | 32.60 | 37.34 | 34.86 |
| Pre-overhaul | 64.32 | 59.89 | 59.13 | 49.34 | 58.77 | 51.71 |
| ProgIter 3 pure | 66.96 | 60.23 | 64.72 | 63.22 | 63.11 | 63.17 |
| tqdm | 77.44 | 83.75 | 80.91 | 87.47 | 80.49 | 83.93 |
| ProgIter 2.0 | 62.48 | 59.96 | 58.99 | 54.65 | 60.09 | 54.60 |
| Rich | 36.98 | 34.56 | 36.30 | 32.47 | 34.67 | 33.64 |

Units: ns/item overhead over a paired bare loop. Rust is **missing**; do not
substitute C numbers for Rust. The initial harness supplies an explicit known
total even for generator workloads, captures output in StringIO, requests
`tqdm(..., disable=False)`, and constructs Rich's normal `track()` with a
non-terminal Console. It does not compare real terminal rendering, arbitrary
unknown-length sources, or equivalent refresh contracts. It randomizes trial
order and cell order, but batches variants in separate subprocesses. Load and
variant-order drift are plausible confounders; confirm before optimizing.

| Variant | Cold import (us) | First use at 16,384 items (us) | Captured bytes across cells | Peak traced bytes across cells |
| --- | ---: | ---: | ---: | ---: |
| C reference | 1999.5 | 247.9 | 121 | 4687--5379 |
| Pre-overhaul | 906.2 | 209.2 | 218--219 | 5226--11953 |
| Pure Python | 1911.8 | 178.5 | 120--121 | 4807--5483 |
| tqdm | 17973.1 | 3423.1 | 121--188 | 7780--8464 |
| ProgIter 2.0 | 605.8 | 229.7 | 218--219 | 5226--5302 |
| Rich | 20623.8 | 1909.5 | 139 | 37486--42997 |

Cold import is the usable entry-point import with interpreter startup excluded;
first use means construction plus first `next`, not total time to exhaustion.
Tracemalloc measures peak traced Python allocations in a separate run, not
RSS, native heap or background-thread memory. The output measurements concern
short captured tasks only. The older [performance report](../performance.md)
contains the measured 13,872-byte Linux Rust no_std speed-profile binary and
its earlier comparison with C. Those data are not a benchmark of the current
portable release wheel.

## 2. Required competitor inventory

Pin the latest suitable stable release of each package at campaign start,
record the versions, lock/hash the benchmark-only environments and retain the
original wheel/sdist identity. Do not compare an old competitor to current
ProgIter without an explicit historical question. Keep comparable supported
Python versions; record an unavailable platform or interface as N/A, not a
loss or zero runtime. No network access in timed workloads.

| Group | Required comparison | Canonical starting interface / distinction |
| --- | --- | --- |
| Historical | Bare loop; ProgIter v2.0.0; `adab5fb43922` | Same source/body with no wrapper, then historical public API |
| Current | ProgIter 3 pure, Rust no_std, C reference | Actual artifacts; explicitly verify Python/native selection. Rust and Python are public candidates; C is an internal control. |
| Speed rival | `progressbar2` (pure, no speedups) | `progressbar.progressbar(items)`; normal automatic fast renderer |
| Speed rival | `progressbar2[fast]` | Same API with optional `speedups` extension installed and confirmed selected |
| General-purpose | `tqdm` | `tqdm(items)`; default output policy plus explicitly forced reporting track |
| General-purpose | `rich` | `rich.progress.track`; additionally compare documented synchronous/no-auto-refresh configuration, if meaningful and available |
| Animated | `alive-progress` | `alive_it(items)`; thread/animation/receipt cost accounted for |
| CLI ecosystem | `click` | `with click.progressbar(items) as bar: ...`; scope included |
| Lightweight | `progress` | `progress.bar.Bar(...).iter(items)` |
| Console/notebook | `fastprogress` | Documented console iterator; do not benchmark a notebook renderer against a TTY without labeling it |

Screen additional maintained progress/iteration libraries on PyPI and in
recent upstream comparisons before freezing the matrix. Include credible
speed-first rivals when they have an equivalent interface. Spinners, shell
filters, notebook-only widgets and progress bars tied to a larger framework
can be discussed separately; do not force them into an unrelated empty-loop
ranking. Record inclusion/exclusion rationale and any meaningful unsupported
features. Do not use package popularity as a proxy for performance.

### Progressbar2: reproduce its published claim

The claim is real and materially relevant. The [4.7.1 PyPI release](https://pypi.org/project/progressbar2/4.7.1/)
(November 17, 2026; inspected December 10) advertises 3.6 ns/item with the
native extra and 26.0 ns/item without it, for a million-iteration loop on
Apple Silicon CPython 3.13 with real PTY output. It reports 1.5 ms import.
These are upstream measurements, not ProgIter results. The project's
[performance explanation](https://progressbar-2.readthedocs.io/en/latest/explanation/performance-and-the-fast-path.html)
describes integer update gating, a lean default renderer and a native
iterator. It also contains a differently stated overhead figure, so pin the
specific release and benchmark rather than conflate numbers from changing
reports. PyPI's provenance identifies source commit
[`a4aba25bb37f3fd35573ab1426f26defb5aa374f`](https://github.com/wolph/python-progressbar/tree/a4aba25bb37f3fd35573ab1426f26defb5aa374f).
Inspect its `benchmarks/bench.py` and `benchmarks/report.md` at that revision
and archive the exact upstream test and settings for reproduction. Check the
actual installed `speedups` version, artifact hash and native iterator type.

- [ ] Reproduce the upstream default-settings benchmark, first unmodified,
  then add ProgIter as a documented adapter in a separate developer copy.
  Keep the original benchmark results alongside our independent results.
- [ ] Compare pure and native with separate clean environments. Installing
  `[fast]` into the pure environment would contaminate the baseline. The
  documented `PROGRESSBAR_DISABLE_FASTPATH` switch affects more than native
  selection, so it is **not** a valid pure-default substitute. Verify what
  each version actually selects; distinguish fast default renderer, full
  widget renderer and native iterator. Never benchmark a silent fallback as
  the named native mode.
- [ ] Inspect the upstream algorithm and contract: actual count visibility at
  yield/resume, exception/close behavior, clock-check cadence, unknown totals,
  redraw conditions, and cold/native loading. Compare both default behavior
  and service-matched configurations. Investigate why the native result is so
  close to the bare loop, without assuming the cause in advance.
- [ ] Reproduce on the primary quiet Linux reference host and, if available,
  an Apple Silicon host to separate platform effects from algorithm effects.
  Use the same machine/interpreter within each comparison. No comparing their
  published 3.6 ns directly to our loaded Linux C measurement.

Other primary interface references: [tqdm](https://pypi.org/project/tqdm/),
[Rich](https://rich.readthedocs.io/en/stable/progress.html),
[alive-progress](https://pypi.org/project/alive-progress/),
[Click](https://click.palletsprojects.com/en/stable/utils/#showing-progress-bars),
[progress](https://pypi.org/project/progress/),
[fastprogress](https://pypi.org/project/fastprogress/).
Review each pinned API before implementing the adapter. In particular, Click
and other libraries can suppress output on non-TTY streams; that is part of
the default-policy comparison, not a zero-cost reporting win.

Implementation note after `65bcaad`: `bench_defaults.py` provides an initial
actual-default CLI track with interleaved variant rounds, per-competitor
interpreter selection, real PTYs and raw stdout/stderr. It covers known-size
range/list and empty/arithmetic loops, not the full matched-service or
long-running workload matrix. See [evaluation](../evaluation.md) for commands
and the [readiness ledger](release_readiness.md) for executed tests and
remaining adapter qualification. Keep the unchecked items below open until
real measurements and the specified acceptance checks are available.

## 3. Two benchmark tracks, not a single leaderboard

**A. Default user experience.** Use each library's normal documented
construction, defaults and actual stdout/stderr policy, including its
threading, animation, auto-disable and cleanup. Capture both streams, count
emissions and report whether progress was actually rendered. Include normal
TTY and pipe/file output. Do not force everyone to emulate ProgIter defaults;
explicit forced-reporting variants must be named separately. Preserve the
existing StringIO benchmark as a named historical M14 screening workload.

**B. Matched service.** Where supported, request comparable progress content,
known/unknown totals, update cadence, stream width, renderer features, and
threading policy. Measure the resulting cadence, not just the requested
settings. Compare synchronous reporting independently of threaded reporting.
Include equal-work no-render measurement and disabled pass-through where the
API supports them; those must not be conflated. Expose all settings. If an
implementation cannot meet the selected service contract, report the reason
and omit that cell from a matched-service ranking. A native count-only gate
is not automatically equivalent to a synchronous bounded-observation engine.

## 4. Workload and metric matrix

Implement in stages: first the common fast-loop matrix, then the long-running
and lifecycle tracks. Use a shared input/body generator, fresh wrapper and
source per trial, exact parity/checksum oracles, and scope cleanup. Avoid
allocating a million-item list in the timed region unless the test explicitly
measures allocation. Include construction and finalization in end-to-end
measurements and isolate warm iteration separately. Check correctness before
timing; report adapter/API errors instead of discarding them as outliers.

| Workload | Cases | Measurements |
| --- | --- | --- |
| Cold startup | Bare interpreter; package import; usable iterator/manager import; CLI one-task run, ordinary site and separately `-S` where meaningful | Process launch separately, import wall/CPU time, import graph, first result and total task latency |
| Small tasks / crossover | 0, 1, 16, 128, 1024, 4095/4096/4097, 16383/16384/16385, 100k items | Construction/first-next/exhaustion; cold vs warm; verify native threshold and selection; unknown total separately |
| Tight loops | Range, list, tuple, generator, custom iterator; known length and genuinely unknown length; empty/cheap arithmetic | Bare and wrapped wall/CPU distributions, absolute paired ns/item, throughput, live count/final state |
| Representative work | Medium Python computation, bounded CPU-heavy work, slow I/O simulation, mixed fast/slow phases | End-to-end wall/CPU, ETA/observation quality, output volume |
| Manual updates | Unit and batch increments; known/unknown and revised totals; postfix and explicit refresh; byte streams | Update cost, render cost, progress accuracy, final outcomes |
| Forced redraw | Real TTY/PTY, redirected logs, multiple widths; comparable fields and explicit cadence | Per-render CPU/wall, writes/flushes, bytes, terminal control sequences, final output validity |
| Long duration | Fixed-duration steady and bursty workloads, idle and abrupt slowdown/recovery, multi-minute captures | Rate/ETA error at checkpoints, progress freshness, p50/p95/max observed reporting delay, useful events/bytes and tokens |
| Composition | Nested tasks, 1/10/100/1000 short tasks, async, thread/process/borrowed executors where available | Total time, memory, worker/refresh thread counts, ownership, output and exception semantics |
| Exceptional lifecycle | Partial consumption, break, close, reset, body/source error, cancellation, changing totals, non-TTY sinks | Correct yielded versus completed counts, final outcome truthfulness, resource cleanup; correctness not a speed ranking |
| Distribution cost | Actual pure/native wheels, sdist, competitor dependency closures | Compressed/unpacked sizes, transitive dependencies, import footprint, install latency/offline behavior, native binary bytes and ABI tags |

Record process-wide CPU time (including library refresh threads), wall time,
thread count/lifetime, and resource peaks separately. Use peak traced Python
allocations **and** a fresh-process RSS/OS high-water measurement, stating
platform units and what each excludes. Isolate memory trials from timing.
For PTY workloads drain the PTY continuously so backpressure is deliberate,
fix dimensions and terminal/locale settings, preserve raw bytes, normalize
CRLF only for analysis when appropriate, and count visible records, carriage
returns, ANSI controls, and actual completed status. Capture stderr as well
as stdout. Record explicit update/observation opportunities; no wall-clock
freshness guarantee while synchronous user code or a source is blocked.
Use deterministic fake-clock tests for mathematical scheduling contracts and
real clocks for empirical overhead/latency; don't infer one from the other.

## 5. Reference-machine methodology and evidence

- [ ] Save original raw loaded-machine results if present; label `screening`
  and do not use for release speed claims. Check that M14 overlay is committed
  and that the benchmark itself and all tested artifacts are identified by
  commit, version, tree/wheel SHA-256 and actual selected implementation.
- [ ] Benchmark on toothbrush after major GPU/CPU/model or build workloads
  stop; confirm with a second host such as namek. Record CPU model, cores,
  affinity, governor/frequency/turbo policy, thermal/clock observations,
  load average, concurrent jobs, RAM, kernel, interpreter build/GIL status,
  OS, Rust/compiler flags, allocator, tool versions, seeds and environment.
  Avoid changing power/affinity settings without the maintainer's approval.
  Pin to a stable core where sensible; record scheduling limitations. Measure
  normal production settings separately from artificially constrained ones.
- [ ] Do a dry-run with small inputs, verify checksums, final counts and actual
  rendering, then sweep sizes/body costs and refresh policies. Select a fixed
  final primary matrix and seeds before collecting comparative results.
- [ ] Improve `bench_release.py` to run randomized **interleaved variant
  rounds** (not only separate batches), retaining paired wrapped/bare order.
  Use multiple fresh workers per variant where needed, same repeat/warmup
  policy and input construction; run at least three independent quiet sessions
  with nine or more measured pairs per primary cell/session as an initial
  plan. Increase iterations/repeats when the signal is near measurement noise.
  Measure warmup convergence and stable CPython specialization; keep cold
  trials fresh and separate. Do not auto-repeat only the unfavorable variant.
- [ ] Log raw totals and overhead differences, sample distribution, median,
  p90, variation and paired/round-level uncertainty (e.g. bootstrap intervals
  resampling independent rounds). Retain negative estimates and label them
  as below resolution if appropriate; do not clamp noise to zero or rank
  ratios with near-zero denominators. Avoid a single mean of heterogeneous
  cell medians as the main result. Report representative cells, effect sizes,
  uncertainty and workload-specific conclusions. Define outlier/interruption
  rules before the run, preserve excluded rows and explain exclusions.
- [ ] Collect real Rust from a successful qualification artifact for the same
  platform and exact candidate. Validate filename tag, binary hash and ABI3
  metadata. Use the pure wheel without extension, and C only as developer
  control. Check native identity in **each** benchmark workload/trial, including
  threshold crossover, not just by importing `_native`. Record actual settings
  and absence of optional native dependencies when claiming pure measurements.
- [ ] Record source, oracle and adapter hashes, all stdout/stderr diagnostics,
  workload parameters, platform manifests, dependency lock and complete
  machine-readable raw rows. Store large runs outside the source tree; commit
  a small summary, commands, artifact hashes and a durable reference to raw
  results. Add deterministic tests for parsers, isolation, workload checksums,
  selection, timing boundary, fallback and report generation. No hard noisy
  nanosecond limit in ordinary shared-runner CI.

## 6. Conditional optimization plan

Do not treat the loaded-machine table as established regression. First
reproduce, then attribute, then change. Establish target budgets on controlled
measurements and keep the earlier roadmap aspirations separate from guarantees.
Aim to meet or improve the historical pure-Python common-loop overhead and
usable import cost, and to compete seriously with the fastest pure/native
rivals on equivalent service. If a gap remains, report it; the fastest single
empty loop is not a necessary condition for a good 3.0 release.

1. **Cold import:** profile fresh `-X importtime`/equivalent runs for bare
   interpreter, old/new package and usable API. Inspect actual import graph;
   measure the marginal cost of events/manual/terminal/typing and lazy
   attributes. Consider moving expensive rarely-used imports to their first
   needed path while keeping `__all__`, `dir`, `help`, pickling, docs and type
   consumers correct. Check cost shifted to first use, not just import.
2. **Python hot loop:** use disassembly, controlled profiles and existing
   candidate harness to attribute per-item overhead to outer iterator/generator
   layers, hot-state reads/writes, deadline branches, clock probes, slow-path
   callbacks and rendering. Sweep bounded probe sizes and compare fixed,
   homogeneous and adaptive modes under identical freshness requirements.
   Investigate specializing common built-in paths while maintaining subclass,
   custom source, arbitrary-precision and reentrant behavior. Do not silently
   change default probe bounds, the meaning of a yielded count, or user-visible
   scheduling contract just to match another library's default number.
3. **Rust hot loop:** measure raw native iterator/kernel and integrated
   production path separately. Attribute any overhead to `yield from`, Python
   generator/resume layers, callback crossings, source iteration and stable
   API reference/count handling. Investigate a direct native iterator fast path
   or lower-cost integer gate only if contract parity is proved first. Keep
   ABI3, no_std, dependency integrity, no hidden Rust allocations and lazy
   loading. Preserve exception identity, reentrancy/GC, close/reset and live
   state; do not specialize by relying on unsupported CPython struct layouts.
   Compare C and Rust under the same algorithm and toolchain policy; optimize
   Rust, not the C control for publication. Measure first-use break-even and
   adjust thresholds only with evidence on small/unknown and large workloads.
4. **Renderer/scheduler:** separately profile actual terminal formatting,
   logging, snapshot/event costs, width queries, and refresh gating. Keep
   default captured output readable and sparse. Measure responsiveness and ETA
   accuracy under nonstationary work. Do not introduce background threads in
   the default synchronous engine as a performance workaround.
5. **Acceptance:** for each change include the pre-change result, proposed
   mechanism, regression tests, repeated paired measurements and fresh build
   qualification when relevant. Reject complexity without a reliable benefit.
   For any remaining regression, record absolute cost, affected workload and
   trade-off; require maintainer acceptance rather than silently waive it.

## 7. Agent and end-to-end evaluation

The 13 existing hand-written executable reference solutions passed in the
initial M14 validation; eight are held-out tasks. This is an oracle check,
not a measured model outcome. Use `llm_usability.py` and `agent_campaign.py`;
commit and test the tools before collecting. Keep actual generated code and
model output isolated from credentials, user files and network during scoring.

- [ ] Run representative capable and smaller local coding models, pinned
  exact model/version, settings, context, prompt templates, seed and allowed
  tools, with at least three trials per condition as the initial protocol.
  Use identical prompts and budgets across compared libraries. Keep name-only,
  basic example, and full installed guide conditions separate. Separate
  reference-solution results, development tasks and held-out task scores.
- [ ] Add cross-library common tasks with executable oracles: plain loops,
  manual/unknown totals, failures and cleanup, nested/async/parallel workloads,
  logger-safe outputs, stream transfers, status/ETA interpretation. Match task
  difficulty and available API documentation. Assess first-attempt correctness,
  semantic preservation, invalid calls, unnecessary setup/context, retries,
  token/cost/time and docs/tool usage. Do not judge by syntax length alone.
- [ ] Add a distinct **open-choice adoption** study: prompts where progress
  is useful but no particular library is requested, equal dependency access
  and explicit environmental constraints. Report actual choice and behavior,
  not implied preference from forced ProgIter tasks. Keep training prevalence
  and prompt/order biases visible; randomize where appropriate. Do not promote
  adoption scores as library quality without correctness.
- [ ] Add **operator** tasks: interpret real captured logs with known truth
  (running, completed, failed, cancelled, slow/not necessarily stalled),
  identify counts and ETA uncertainty, and diagnose problems. Compare bytes,
  records, selected tokenizer token counts, correct outcomes and false stall
  claims. Include high-fan-out workloads and long-running phase changes.
- [ ] Use actual end-to-end scripts in ordinary workflows, including short CLI
  tools, large CPU loops, manual file/byte transfer, concurrent tasks, and
  captured CI/agent logs. Verify correct results, lifecycle and stdout data
  isolation. Report concrete examples rather than unsupported broad superiority.

## 8. Exit criteria and published claims

M14 closes when the expanded harness passes adapter/oracle regressions, the
pinned primary competitor set (including Progressbar2 pure and native) has
been measured under controlled conditions, Rust release-wheel performance is
known for approved native targets, and the performance report includes both
user-default and comparable-service results. If a native platform cannot be
measured, mark it unapproved for native publication or explicitly narrow the
claim. Close or accept documented startup/hot-path trade-offs, report real
agent trials or explicitly defer claims that require them, and preserve the
raw evidence and reproduction commands. Have the maintainer approve the
remaining limitations. M15 requires a truthful public summary; avoid
"fastest" or "best for agents" as empirical claims unless a sufficiently
broad, reproducible and scoped comparison supports them. Publish a matrix
and identify where other libraries win. Retain the universal pure wheel even
if the accelerated wheel is fastest. Archive historical experiments only
once current comparisons and reference tests no longer depend on them.
