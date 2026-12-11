> Historical M9c report: M9d supersedes its version-specific ABI policy. See
> `progiter_3_stable_abi.md` for the current stable-ABI contract and build instructions.

# M9c: Native release hardening and startup budget

## Decision and scope

M9b's C implementation is the current production candidate; it is not yet a
published native wheel. Keep it while investigating Rust. This pass does not
change the public task API, renderer defaults, scheduling or cold thresholds.
The pure Python wheel remains the default, with no mandatory dependencies or
compiler requirement.

There are two distinct goals: reduce normal startup cost and qualify optional
native code without requiring every ProgIter user to load it. Do not optimize
only a million-item warm loop. Evaluate import, first use, steady iteration,
semantics, binary footprint, and distribution together.

## Import budget

The public `ProgressManager` and `manager` exports are now resolved lazily.
`ProgIter` itself is still eagerly available, and `from progiter import *`,
`dir(progiter)`, direct manager imports and class identity remain supported.
Manager users still pay the manager import cost; we are moving that cost to
where it is needed rather than eliminating it. No executor stack or native
extension should be imported merely to use a small standalone loop.

Reference measurement: CPython 3.13.5, Linux x86-64, AMD EPYC 9V74, 25
alternating randomized trials in fresh `-I -S -B` interpreters, after priming
filesystem and bytecode caches. The excluded `site` startup is intentional:
otherwise sitecustomize or a preloaded library can conceal transitive imports.
See `progiter_3_import_reference.json` for raw timings and module lists.

| Measurement | M9b | M9c |
| --- | ---: | ---: |
| Package import | 17.770 ms | 8.486 ms |
| Access ProgIter class | 0.010 ms | 0.011 ms |
| Small standalone run (one item) | 0.096 ms | 0.117 ms |
| Subsequent manager access | 0.001 ms | 8.949 ms |

These are local measurements and not comparable directly to previous
site-enabled import times on toothbrush. No steady-loop improvement is
claimed here. `bench_kernel.py` retains its previous site-enabled default,
with `--cold-no-site` available for explicitly isolated measurement.

```bash
cd ~/code/progiter
out="$HOME/progiter-benchmarks/$(hostname)-$(python -c 'import platform; print(platform.python_version())')"
mkdir -p "$out"
git worktree add --detach /tmp/progiter-m9b-import 536f5f8
python dev/benchmarks/bench_import.py --baseline /tmp/progiter-m9b-import \
    --repeat 25 --output "$out/m9c-import.json"
```

## Native ABI and compatibility

`progiter._native` now declares private `KERNEL_ABI=1` and an
`IMPLEMENTATION` identifier. A stale M9b binary without that marker is rejected
at its first eligible use with a warning; Python remains available. Rebuild
an editable checkout with `PROGITER_BUILD_NATIVE=1 python setup.py build_ext
--inplace --force` before native tests. The loader validates the marker and
presence of the State and Kernel factories, not the implementation's safety;
that requires testing. Do not use arbitrary untrusted native binaries.

The C extension declares no isolated subinterpreter support on CPython 3.12+
and explicitly requires the GIL on 3.13+. Native build and selection remain
restricted to conventional CPython. Alternative interpreters, free-threaded
CPython, and unsupported subinterpreter configurations are not native release
targets. No stable ABI/abi3 claim is made.

New tests stress state and kernel reference ownership, cycles through Python
objects, object and integer-boundary arithmetic, source failure, lazy imports,
and stale-module fallback. The target suite can be run with the debug allocator:

```bash
PROGITER_BUILD_NATIVE=1 python setup.py build_ext --inplace --force
PYTHONMALLOC=debug python -m pytest -q -rs tests/test_kernel.py tests/test_native_hardening.py
```

For Linux GCC/Clang UBSan, build into a new separate directory (requires
setuptools, compiler, Python headers and installed test dependencies):

```bash
CFLAGS='-O1 -g -fsanitize=undefined -fno-sanitize-recover=undefined' \
LDFLAGS='-fsanitize=undefined' \
python dev/benchmarks/build_rust_kernel.py --implementation c \
    --output-dir /tmp/progiter-m9c-ubsan
(cd /tmp/progiter-m9c-ubsan && \
    PYTHONMALLOC=debug UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
    python -m pytest -q tests/test_kernel.py tests/test_native_hardening.py)
```

The local C target tests passed with UBSan and the debug allocator. Address
sanitizer, leak sanitizer, cross-platform validation, free-threaded fallback
validation on a real free-threaded build, and release ABI review remain open.

## Rust comparison (developer-only, initially uncompiled)

A PyO3 0.27.2 candidate lives in `dev/benchmarks/rust_kernel`. It uses the same
private state/kernel protocol. The implementation uses native i64 counters and
Python objects for non-exact integers and out-of-range values, GC traversal,
explicit reentry checking, and releases state borrows before calling probes.
The only explicit unsafe operation in the candidate is the CPython in-place
addition fallback. PyO3 itself necessarily uses native/unsafe internals. Rust's
safe abstractions do not establish Python reference correctness or semantic
parity. Do not enable or distribute the Rust candidate until it compiles and
passes the same tests. The current environment has no Rust/Cargo toolchain or
cached PyO3 dependencies; no compilation or performance claim is made for it.
The candidate may need fixes on the first real build. See the pinned version's
protocol reference at https://pyo3.rs/v0.27.2/class/protocols.

The build helper copies source and tests into **new separate directories**.
It never overwrites the C extension in the active checkout. It requires a
native Rust toolchain and first-build Cargo dependency access. Subsequent
builds can reuse the generated Cargo.lock via `--lockfile` and `--offline`
when dependencies are cached. Build records capture compiler, source and
binary hashes and the lockfile hash. Use the same Python interpreter and
machine for both builds.

```bash
cd ~/code/progiter
out="$HOME/progiter-benchmarks/$(hostname)-$(python -c 'import platform; print(platform.python_version())')"
mkdir -p "$out"
c_root="$out/m9c-c"
rust_root="$out/m9c-rust"
python dev/benchmarks/build_rust_kernel.py --implementation c --output-dir "$c_root" && \
python dev/benchmarks/build_rust_kernel.py --output-dir "$rust_root" && \
(cd "$c_root" && python -m pytest -q -rs tests/test_kernel.py tests/test_native_hardening.py) && \
(cd "$rust_root" && python -m pytest -q -rs tests/test_kernel.py tests/test_native_hardening.py) && \
python dev/benchmarks/bench_kernel.py --checkout "$rust_root" --baseline "$c_root" \
    --require-native --cold-no-site --items 1000000 --repeat 9 --cold-repeat 7 \
    --output "$out/m9c-rust-vs-c.json"
```

The comparison records both checkouts' Python and native results, including
binary identity, cold extension import and first-use timings. `--require-native`
fails if either integrated checkout falls back instead of running the intended
kernel. The two build roots must not already exist; pick new names on retry
instead of overwriting a prior experiment. Run `--full` for more source and
loop-body types. The C-versus-C smoke run validated the comparison path; it is
not evidence for Rust. Benchmarks must follow parity tests, not precede them.

Prefer Rust if it passes correctness and has comparable overhead and startup
cost (inspect paired distributions rather than a single time), binary size,
portable builds, and maintainability. If PyO3's per-item dynamic borrowing and
reference manipulation are too costly, investigate narrower FFI or retain C;
we should not pay a significant performance tax simply for implementation
language. The ABI permits changing native implementation without exposing new
public APIs.

## Packaging and release gates

The opt-in `.github/workflows/native-ci.yml` is separate from the generated
pure-Python workflow. It is manually dispatched, runs C tests/builds on Linux,
macOS and Windows with Python 3.10/3.13/3.14, and optionally attempts the Rust
probe on Linux. It does not publish. This matrix has not been executed here.
The wheel checker rejects a pure wheel containing any native binary or a
platform wheel missing its expected binary. Both local wheel variants passed
this structural check, including the pure wheel built after an in-place native
build. This does not establish manylinux/musllinux or macOS policy compliance;
release repair tooling, installed-wheel matrix testing and publication remain
separate work. Preserve compiler-free source installs.

Release criteria: successful native parity and stress tests on target systems,
ASan/UBSan and debug validation, import/first-use replication, correct wheel
metadata and clean installation, and documented fallback for unsupported
interpreters. Do not enable automatic native publication until these gates and
xcookie configuration are reconciled. M10 can ship pure Python even if native
release qualification is deferred.
