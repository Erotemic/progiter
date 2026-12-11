# M9b: Integrated iteration kernels and startup budget

Status: experimental production integration, not a binary-wheel release. The
M9a research code and benchmark corpus are retained. This integration is based
on M9a and the independently reproduced toothbrush measurements.

## Architecture and constraints

- One Python engine still owns lifecycle, scheduler, measurements, events,
  rendering, and final outcomes. The kernel only advances the count at yield
  and invokes the existing probe after resume if its deadline has passed.
- Ordinary built-in synchronous tasks use a private slotted Python state or an
  equivalent optional native state. Arbitrary subclasses use the Python
  attribute protocol; do not change their identity or bypass overrides.
- The native state stores machine-sized exact integers when possible and
  falls back to Python objects for larger values or other numeric objects.
  The original Python state is restored in a finally block. A retained
  iterator observes manual increments, count corrections, and closure.
- The generator remains responsible for lifecycle and exceptions. Native
  types are GC-aware and use per-module heap types. The kernel is private,
  GIL-enabled CPython only, and does not use a limited-API ABI.
- Disabled iteration returns the source iterator directly. Manual, async,
  explicit per-item statistical work, and arbitrary subclasses do not need
  the extension. The default pure-Python wheel needs no compiler.
- State extraction and shallow copies preserve the historical counter fields
  without retaining the native state. This is not a new pickle guarantee:
  the existing metadata mapping proxy is not generally pickleable. Private
  instance-dictionary layout changes; do not rely on private fields in vars().

## Import policy and cost model

`import progiter` never imports `progiter._native`. Construction and iterator
creation are also separate from the optional import. The cold selection
policy initially requires at least 16,384 estimated remaining items (known
integer total/count); unknown-length cold runs remain Python. After successful
loading, runs with at least 4,096 estimated remaining items or unknown totals
can use native. These are provisional internal heuristics, not a guarantee of
actual source length or a public option. A failed optional import is cached
for the life of the process. A genuinely missing optional module falls back
quietly; another import/link error emits a warning and falls back. Use
`PROGITER_DISABLE_NATIVE=1` for an explicit Python-only run.

The initial pilot used a 4,096-item cold cutoff. The exploratory measurements
in `progiter_3_native_startup_exploratory.json` showed a roughly 190 us median
extension load (AMD EPYC 9V74, CPython 3.13.5); a cold 4,096-item run was slower
than the Python path, and a single unknown item unnecessarily paid the import
cost. With about 35 ns/item warm savings, a nominal break-even for the import
alone is around 5,400 items. Use a more conservative threshold for now; the
first-use overhead depends on hardware, filesystem, interpreter, workload,
and scheduling. Cold unknown-length runs deliberately forgo possible speedup
rather than pay speculative startup cost. Later promotion of a long-running
unknown source is a separate experiment; it must preserve iterator protocol
and exact scheduling traces.

## Build and reproduction

From the repository root, use a conventional GIL-enabled CPython. The default
build stays pure Python. Build native explicitly using a C compiler and
setuptools (use a clean checkout/build directory for wheel production):

```bash
uv pip install 'setuptools>=77'
PROGITER_BUILD_NATIVE=1 python setup.py build_ext --inplace
python -m pytest -q tests/test_kernel.py
python -m pytest -q progiter tests
```

M9a's separate developer probe is not needed for the integrated kernel. To
also exercise the earlier experimental native candidates, include its build
output on `PYTHONPATH` as described in `progiter_3_performance.md`.

For a same-machine baseline comparison, use a separate checkout at the M9a
commit (replace the path or revision as necessary). The new benchmark works
with or without a baseline and records the actual selected kernel, warm paired
trials, source/binary hashes, and cold import/construct/first-yield/total-run
measurements in fresh isolated interpreters:

```bash
cd ~/code/progiter
out="$HOME/progiter-benchmarks/$(hostname)-$(python -c 'import platform; print(platform.python_version())')"
mkdir -p "$out"
git worktree add --detach /tmp/progiter-m9a d1ccbd9
python dev/benchmarks/bench_kernel.py --baseline /tmp/progiter-m9a \
    --items 1000000 --repeat 9 --cold-repeat 7 \
    --output "$out/m9b-integrated.json"
python dev/benchmarks/bench_kernel.py --show "$out/m9b-integrated.json"
```

Use `--full` for list/generator and arithmetic workloads. For quick runs use
`--items 200000 --repeat 5 --cold-repeat 3`. Benchmark reports include raw
samples, not just medians. Cold times do not include interpreter process launch;
filesystem caches may already be warm. The steady matrix excludes wrapper
construction and compares randomized paired samples against a bare loop.
Baseline and integrated variants use separate processes to avoid mixing source
trees; differences between those processes are not strictly paired. The final
reference report uses the more conservative selection policy. Startup timing
is noisy and is not a CI assertion; no extension import at ordinary package
import is a deterministic CI assertion.

Wheel experiments (run from separate clean trees, or build each wheel from the
same fresh source distribution to avoid stale binary build artifacts):

```bash
python -m pip wheel --no-deps --no-build-isolation -w /tmp/progiter-pure .
PROGITER_BUILD_NATIVE=1 python -m pip wheel --no-deps --no-build-isolation -w /tmp/progiter-native .
```

## C versus Rust

C is the measured first implementation, not a final language decision. The
private boundary is small: State(count, deadline, finished), Kernel(state,
source, probe), and ordinary iterator operations. Keep the same contract if
replacing the module with a Rust implementation. Compare equivalent PyO3 or
raw-FFI implementations under identical scheduling and workloads. Rust is
preferred if steady overhead, cold load, wheel size, build reliability and
correctness are comparable. No Rust toolchain or cached PyO3 sources were
available for M9b, so that pass included no Rust implementation or unsupported
performance claim. M9c adds a developer-only candidate; see
`progiter_3_native_hardening.md` for its unverified status and comparison gate. Avoid adopting Rust solely for language
preference if it adds meaningful overhead, dependencies, or unsafe complexity.

## Release gates

- Validate no binary and native-enabled builds on supported Python versions,
  Linux, macOS, Windows, and relevant CPU architectures. Free-threaded CPython
  and alternative interpreters use Python fallback; no native support claim.
- Run native sanitizer/debug and refcount/GC stress tests, validate old
  subclass/state behavior and evaluate manual/per-item performance separately.
- Replicate cold and warm benchmarks on toothbrush and namek and measure wheel
  size/import budgets. Keep a pure wheel and compiler-free sdist installation.
- Decide CI wheel production/xcookie regeneration strategy before distributing
  binaries. The new setup.py is deliberately opt-in; do not enable automatic
  native publishing in this milestone. The existing xcookie configuration
  predates this file and will need reconciliation before regeneration.
- Make a release decision from evidence. If native performance or portability
  is insufficient, ship the improved pure-Python path without native wheels.
