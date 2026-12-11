# M9a: Reproducible performance investigation

Status: research implementation. Baseline: 189877a61b0b plus the cumulative
M8 overlay. The installed package and its default behavior are unchanged.
Candidate implementations are developer tooling, not public backends.

## Questions and invariants

Before introducing a native dependency, measure how much of the overhead is
attributable to Python attribute access, Python integer arithmetic, generator
suspension, adaptive clock probing, and actual rendering. The comparison must
preserve the M1-M8 contracts:

- A yielded item is counted immediately. A snapshot in the loop body sees it.
- Manual increments and corrections to `n` between yields are visible to the
  next count, deadline check, sample, and display.
- Closing a task stops a retained iterator; exhaustion, early closure,
  cancellation and failure remain distinct outcomes.
- Observations happen at the same count/time opportunities. In particular,
  automatic mode retains its bounded probe gap; homogeneous mode is a distinct
  explicitly selected tradeoff, not a substitute for auto mode in comparisons.
- Disabled iteration returns the source iterator directly. Lifecycle, event
  sinks and rendering stay in the shared Python engine.
- No new runtime dependency, required compiler, thread or public option.

Caching a count in a generator local, updating it only once per batch, or
removing the `finished` check would change observable semantics. Do not adopt
those shortcuts merely to improve an empty-loop number.

## Experimental implementations

`dev/benchmarks/iteration_candidates.py` builds full-engine variants:

| Candidate | Change |
| --- | --- |
| `private_slots` | Pure Python slots for `_iter_idx` and `_next_measure_idx`; public `finished` remains a normal attribute. |
| `slots` | Also slots `finished`; preserves the inherited instance dictionary for other attributes. |
| `native_attrs` | CPython iterator kernel with ordinary Python attribute access. |
| `native_slots` | CPython kernel with direct state slots containing Python objects. |
| `native_ints` | CPython kernel with native machine-sized integers when possible, falling back to Python objects for out-of-range or non-exact-integer values. |

The native kernel is delegated to by a Python generator. The generator owns
lifecycle, failure handling, and successful `end()` dispatch; the kernel owns
only obtaining the next source item, incrementing its count and invoking the
existing probe on resume. The explicit per-item statistical path falls back to
the production loop. Direct-state experiments assume their own state layout;
they do not promise compatibility with subclasses replacing state descriptors.
The native-integer candidate materializes an integer on Python observation;
identity of the materialized integer is not a contract. It preserves numeric
values, including negative and arbitrary-precision corrections. None of these
classes are exported or intended to be serialized as production objects.

The native experiment is ordinary C, built separately from the runtime wheel.
There is no import from `progiter` into the experimental module and no change to
package build requirements. It is only supported as an experiment on regular
GIL-enabled CPython; free-threaded builds are rejected. Windows, macOS, other
Python versions, compiler configurations, sanitizers and packaging have not
been validated here.

## Reproducing the measurements

From the repository root, using the same interpreter for building and running:

```bash
out="$HOME/progiter-benchmarks/$(hostname)-$(python -c 'import platform; print(platform.python_version())')"
mkdir -p "$out"

# Pure Python: no additional installation required.
python dev/benchmarks/bench_perf.py run \
    --items 1000000 --repeat 9 --warmup 2 --body empty \
    --output "$out/python.json"

# Optional native candidates (setuptools, a C compiler, and Python headers).
python dev/benchmarks/build_native_probe.py --output-dir "$out/native"
python dev/benchmarks/bench_perf.py run \
    --items 1000000 --repeat 9 --warmup 2 --body empty \
    --native-dir "$out/native" --output "$out/native.json"

python dev/benchmarks/bench_perf.py show "$out/native.json"
```

In a uv virtual environment that lacks setuptools, `uv pip install setuptools`
provides the build tool. Install competitors only in the benchmark environment
if desired: `uv pip install tqdm rich progressbar2 alive-progress`. To compare
progressbar2 with its optional native accelerator, use a separate environment
with `uv pip install 'progressbar2[fast]'` and record a separate report. Do not
use `PROGRESSBAR_DISABLE_FASTPATH` to simulate its ordinary pure-Python mode:
that flag disables other optimizations too. The benchmark uses the idiomatic
`progressbar.progressbar()` wrapper; the full matrix also includes the full
`ProgressBar` class. See the project's [performance documentation](https://progressbar-2.readthedocs.io/en/latest/explanation/performance-and-the-fast-path.html).
Optional competitors absent from the environment are recorded as unavailable.
Use `--no-competitors` to isolate ProgIter. The progressbar2 and alive-progress
adapters were checked against their documented APIs but have not been executed
in this environment. Enlighten's manual-counter API is not equivalent to an
iterator wrapper and is not included in this matrix.

For a wider workload matrix (longer runtime):

```bash
python dev/benchmarks/bench_perf.py run --full \
    --items 100000 --repeat 7 --warmup 2 \
    --native-dir "$out/native" --output "$out/full.json"
```

To replicate the reference run specifically:

```bash
python dev/benchmarks/bench_perf.py run --items 300000 --repeat 7 --warmup 2 \
    --source range --source list --source generator \
    --body empty --body arithmetic --native-dir "$out/native" \
    --output "$out/reference.json"
```

For the native candidate parity suite:

```bash
PYTHONPATH="$out/native${PYTHONPATH:+:$PYTHONPATH}" \
    python -m pytest -q tests/test_perf_candidates.py
```

The normal suite does not need the native module; those cases are skipped
when it is absent. Rebuild the experimental binary when changing Python or C
source. The reference build records source and binary hashes and compiler
configuration. The report contains local paths, CPU details, and git status;
review it if sharing beyond the project.

To isolate one case (the paired bare loop is always included):

```bash
python dev/benchmarks/bench_perf.py run --items 1000000 --repeat 9 \
    --body empty --case progiter.default --no-competitors \
    --output "$out/default-only.json"
```

Use `--checkout /path/to/other/checkout` to run the same harness against a
separate source tree without installing it. For pre-M8 versions use
`--no-candidates` and select supported cases explicitly. A separate worktree
is convenient for comparisons. Compare reports with the same workload,
interpreter, CPU affinity and trial settings:

```bash
python dev/benchmarks/bench_perf.py compare "$out/before.json" "$out/after.json"
```

Run on an otherwise idle CPU. On Linux, optional `taskset -c CORE` reduces CPU
migration; choose a core allowed by the process affinity. Use the same core
for matched comparisons. No GPU is needed. Prefer multiple independent runs
and different Python versions over tuning solely to a single machine. Unset
`PROGITER_*` overrides (the harness refuses them); other library-specific
configuration can affect competitor results. Record any changes to CPU power
policy or interpreter build.

### Timing methodology

- Source and wrapper construction are outside the measured interval. Lazy
  setup, finalization, rendering and stream writes to `os.devnull` occur inside.
- Each case is checked before measurement for exact source order/content and
  length; current ProgIter versions additionally check count and completion.
- Trials contain each case once, in seeded randomized order. Warmup trials
  are discarded. Report every measured sample and order, median, MAD, minimum
  and maximum. Overhead is the median of **paired trial-minus-bare** values;
  not the difference of independent medians. Negative near-zero results can
  be measurement noise. These are not confidence intervals.
- Sources are range, a preconstructed list, and a fresh generator. All wrap
  cases are given the known total for this experiment. Bodies are empty,
  integer arithmetic and optionally hashing. Arithmetic/hash checksums verify
  comparable loop results; source validation is also independent of timing.
- Explicit homogeneous, fixed-frequency, auto caps and rendering modes are
  distinct policies. Competitors have different sampling/refresh semantics;
  their rankings are descriptive, not a controlled responsiveness comparison.
- Fresh-process import measurement excludes interpreter process launch, but
  does not guarantee a cold filesystem cache. Specialized bytecode and source
  hashes help interpret CPython-specific behavior; they are not portable claims.
- This is a single-process harness; CPU scheduling, turbo, GC, background
  work and specialization history can still affect results. `--case` supports
  separate-process focused runs. No automatic wall-clock CI thresholds.

### Other performance dimensions

The earlier reproducible tools remain part of the campaign:

```bash
python dev/benchmarks/bench_scheduler.py > "$out/scheduler.json"
python dev/benchmarks/bench_output_budget.py --compact > "$out/output.json"
python dev/benchmarks/bench_terminal.py > "$out/terminal.json"
```

The scheduler simulation is deterministic and compares responsiveness, not
wall-clock throughput. The output tool measures bytes/records and optionally
actual tokens (`--tokenizer`, requiring tiktoken). The terminal tool measures
frame formatting. These should accompany any eventual release performance
claims. We do not trade bounded observations for a faster benchmark score.

## Reference results

The reference run used CPython 3.13.5 on an AMD EPYC 9V74, pinned to CPU 2,
300,000 items per case, seven measured trials after two warmup trials, and
six source/body combinations. The complete raw measurements are in
`progiter_3_performance_reference.json`. tqdm 4.67.3 and Rich 15.0.0 were
available; progressbar2 and alive-progress were not installed.

Median paired overhead, ns/item (automatic mode unless indicated):

| Workload | Current | Private slots | All slots | C attrs | C object slots | C integers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| range/empty | 87.80 | 77.77 | 70.60 | 110.25 | 49.90 | 36.20 |
| range/arithmetic | 84.89 | 77.19 | 77.25 | 117.39 | 65.25 | 34.23 |
| list/empty | 90.27 | 80.43 | 72.45 | 111.44 | 55.26 | 35.56 |
| list/arithmetic | 93.16 | 90.31 | 77.60 | 132.64 | 57.00 | 34.85 |
| generator/empty | 95.93 | 94.01 | 76.35 | 119.85 | 59.46 | 40.68 |
| generator/arithmetic | 90.19 | 80.81 | 79.36 | 110.44 | 56.95 | 53.18 |

For the empty range workload, matched explicit homogeneous overhead was
63.90 ns for the current implementation and
15.78 ns for the native integer candidate.
Fixed-frequency (256) native integer overhead was 20.45 ns.
The same workload measured tqdm at 115.30 ns and Rich track at 45.05 ns;
refresh policies differ. Native integer state is the strongest candidate in
these measurements; generic native attribute access was consistently slower.
Pure-Python slots improve empty-loop results, especially when all three hot
fields move into slots, but the size of the gain varies by workload.

The native prototype has no production distribution or runtime integration.
These results do not establish equivalence to competitors in latency,
semantics, or platform coverage. Replicate before selecting a shipping design.

## Decision gate and follow-through

Prefer a pure-Python improvement if the gain replicates and does not introduce
compatibility costs. Slots warrant investigation, but changing the production
layout needs tests for instance dictionaries, copy/serialization compatibility,
subclass overrides and managers. In particular do not quietly move the public
`finished` attribute out of the instance dictionary without auditing consumers.
Native acceleration is worth a second milestone only if matched measurements
show meaningful improvement beyond pure Python. Native object access alone is
not a justification for an extension. A shipping implementation would need
an explicit fallback for unsupported subclasses and interpreter/platforms,
ABI and wheel strategy, source-only installation, no mandatory compiler,
reference and error-path auditing, sanitizer tests, and parity beyond the
current candidate trace fixtures. A single-machine microbenchmark is not
sufficient for that decision.

M9a provides the reproducible research apparatus; M9b is the decision and any
production optimization based on replicated results. Native acceleration is
not a 3.0 release gate. The 25 ns pure-Python and 5 ns native overhead goals
remain stretch goals, not promised performance or acceptance criteria for a
correct release.
