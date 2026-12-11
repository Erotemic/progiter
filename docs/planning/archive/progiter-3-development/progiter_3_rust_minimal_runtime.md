# M10c: Minimal-runtime Rust experiment

## Motivation and scope

The M10b toothbrush sweep established that the raw Rust FFI implementation
can match C's steady-state overhead, but the fat-LTO Rust binary was 280608
bytes against 23680 bytes for stripped C. Its executable section was about
210 KiB against 7 KiB for C. Ordinary compiler-profile tuning did not close
that gap. The next hypothesis is that removing the target Rust standard
library will substantially reduce code and first-use costs. This is a
Linux developer experiment, not a production backend switch.

## Architecture

Reuse `rust_kernel/src/raw.rs` unchanged except for the implementation
identity supplied by the crate root. The new `rust_kernel_core` crate targets
CPython 3.10 stable ABI and optionally uses `#![no_std]`. Its build script
checks the stable ABI floor. Build tools and build dependencies may use std;
the target no_std shared library must not. The existing 0.27.2 raw FFI
candidate and C control remain intact. No additional Python runtime dependency
or eager import is introduced.

PyO3 0.29.0 declares its FFI crate no_std, but its pre-3.14 compatibility
thread-attachment helpers still import std. See the pinned upstream source:
https://github.com/PyO3/pyo3/tree/v0.29.0/pyo3-ffi/src

`prepare_core_bindings.py` uses Cargo to fetch the exact version from the
registry and copies it into an isolated candidate build directory. It removes
only the std import, the two unused thread-attachment wrapper APIs
(`PyGILState_Ensure`, `PyEval_RestoreThread`), and their thread-parking guard.
It does NOT change the wrappers to skip interpreter-shutdown safeguards or
replace them with unchecked calls. The kernel runs on an already attached
CPython thread and does not need either API. Exact source anchors must match;
all changes are calculated before writing. Record every upstream and patched
file hash, Cargo.lock, and dependency tree. This narrowed private binding copy
is not suitable as a general PyO3 replacement. Do not edit the Cargo cache.

The no_std crate uses panic=abort and a panic handler that calls CPython's
stable Py_FatalError. Its rejecting Rust global allocator is intentional:
Python objects are allocated by CPython, and the kernel requires no Rust heap.
An attempted Rust heap allocation or unexpected Rust panic is fatal. This is
an explicit experimental limitation, not a substitute for a safety audit.
Normal Python exceptions still propagate through the existing raw kernel.
The FFI-only control already uses non-unwinding extern C slots. No fake
personality, allocator, or unwinding stubs are introduced. A duplicate panic
handler would reject a target std dependency at compile time. The linker
report and ELF check also look for runtime leakage, unresolved Rust runtime
symbols, and version-specific Python linkage. These checks are complementary,
not a formal proof of the absence of every runtime component. libc and
compiler-builtins are allowed. The candidate does not attempt no-libc.

## Controlled sweep

| Label | Bindings | Target runtime | Profile |
| --- | --- | --- | --- |
| baseline | C Limited API | C | stripped |
| ffi-fat | 0.27.2 | std | fat LTO |
| modern-fat | narrowed 0.29.0 | std | fat LTO |
| modern-abort | narrowed 0.29.0 | std | fat LTO, abort |
| current (nostd) | narrowed 0.29.0 | no_std | fat LTO, abort |
| nostd-s/z (optional) | narrowed 0.29.0 | no_std | size levels s/z |

The no_std candidate is built first so compiler errors are found quickly.
The modern candidates share one generated Cargo.lock and exact patched
binding hashes; the Rust candidates share the raw kernel hash. The sweep
requires successful ABI3 symbol audits, actual native selection, and the
existing debug-allocator parity suite before timing. It records binary size,
DEFLATE payload, ELF sections and dynamic symbols, linker-map archive names,
startup and cold workloads, and all 18 steady-state workload cells. Raw link
maps remain in the build directories. Timing ratios use paired bare-loop
measurements within each checkout, not paired cross-process measurements.

```bash
run="$HOME/progiter-benchmarks/m10c-$(date +%Y%m%d-%H%M%S)"
python dev/benchmarks/bench_rust_size.py --minimal-runtime \
    --output-dir "$run" \
    --python "$(uv python find 3.10)" \
    --python "$(uv python find 3.11)" \
    --python "$(uv python find 3.12)" \
    --python "$(uv python find 3.13)" \
    --python "$(uv python find 3.14)"
```

`--size-profiles` also builds the no_std s/z variants. `--quick` is a small
workload smoke comparison, not final qualification. `--offline` uses cached
Cargo dependencies. Require Cargo, Rust, readelf, strip, abi3audit, pytest,
and the first-time dependency fetch. The optional `--python` arguments run
the identical no_std binary with those interpreters and verify its identity.
The builder accepts `--lockfile` for reproducing a modern candidate; keep the
sweep's `modern-Cargo.lock` with its reports.

```bash
(cd "$run" && tar -czf "$HOME/progiter-m10c-results.tar.gz" \
    results.json summary.json modern-Cargo.lock \
    *-parity.txt *-abi3.json */native-build.json)
```

## Gates and next decision

Target 30-50 KiB or less, a compressed payload close to stripped C, native
extension load cost close to C, and overhead within 10% of C on each cell.
These are goals, not results. No Rust toolchain was available to the author
in this environment. The new crate, exact registry-source patch, real link
maps, abi3audit, and cross-version execution still need to pass on toothbrush.
The Python tooling has synthetic source-patch and artifact-check tests. The
production C extension and compiler-free fallback remain unchanged. Do not
promote the no_std experiment until its real results and fatal-error policy
have been reviewed; qualify other platforms separately.
