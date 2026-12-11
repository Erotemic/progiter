# M10a: Initial release audit and direct-FFI Rust experiment

## Status and prior evidence

The production accelerator remains the C implementation, with the compiler-free
Python fallback, lazy loading, and a CPython 3.10 stable ABI floor. The previous
Linux x86-64 qualification on toothbrush executed the same binary on CPython
3.10.16, 3.11.13, 3.12.13, 3.13.13, and 3.14.2; all reported SHA-256
`837eee7b68e3dee0d27d652e6949b97a6cf6a7230cfa3af7b3f35546de27ee7f`.
This is a local smoke qualification, not certification of every platform or
full compatibility test suite on every Python minor.

The earlier C and PyO3 experiment on toothbrush measured 34.14 versus 58.99
ns/item in automatic mode, 14.53 versus 39.97 in homogeneous mode, and 20.60
versus 46.36 at fixed frequency. These were pre-ABI3 comparisons; do not treat
them as the direct-FFI Rust result. M9d's ABI3 C results were 32.803, 13.858,
and 19.237 ns/item respectively. The next experiment must compare binaries
built from the same current Python engine and stable-ABI floor.

## Rust candidate

The original PyO3 `pyclass` implementation is retained byte-for-byte in
`dev/benchmarks/rust_kernel/src/pyo3_kernel.rs`. `lib.rs` selects the original
implementation by default or `raw.rs` with the `raw-kernel` Cargo feature.
Both use pinned PyO3 0.27.2 bindings, `abi3-py310`, release optimization,
thin LTO, and a single codegen unit. The build configuration checks the ABI
floor. The raw candidate uses only the low-level `pyo3::ffi` interface rather
than PyO3's per-item borrow machinery. Neither experiment is shipped in the
runtime wheel; the existing C kernel and Python engine are untouched.

The direct candidate registers heap types through stable-ABI type specs.
The `tp_iternext` slot reads and mutates native integer fields, checks the
measurement deadline, calls `PyIter_Next`, and returns the owned item directly.
It retains the exact scheduling and count-at-yield contract. It must read
count *after* invoking the source: arbitrary Python code in `__next__` can
correct live progress state. Out-of-range integers and other Python objects
use the in-place-add and comparison path. Owned temporary references are
released via a small Rust RAII wrapper. The GC traverses heap type references
and Python objects held by state and kernel. The kernel rejects recursive
advancement and converts hook StopIteration to RuntimeError with cause.

The implementation is unsafe FFI, not memory-safe Rust in the broad sense.
It intentionally avoids storing Rust mutable references across Python calls.
Conventional CPython's GIL and the existing loader/ABI rules remain required.
Raw free-threaded use is unsupported. Do not promote the raw candidate merely
because it is written in Rust. It must pass ABI symbol audit, exact trace
parity, reference ownership and GC tests, reentrancy, overflow, same-binary
cross-version tests, debug allocator stress, and platform qualification.

The Rust toolchain and dependency network were not available in the authoring
environment. The direct candidate and changed build configuration are source
experiments, not compiled results. No Rust speedup or safety improvement is
claimed. The current C and Python runtime and the Python comparison harness
were exercised locally. The previous PyO3 implementation remains a baseline.

## Run on a developer machine

Run from the repository root. The output directory must be new; no native
binary in the source checkout is modified. `--audit` requires abi3audit.

```bash
out="$HOME/progiter-benchmarks/$(hostname)-$(python -c 'import platform; print(platform.python_version())')"
run="$out/m10a-rust-comparison-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$run"
for impl in c rust rust-ffi; do
    python dev/benchmarks/build_rust_kernel.py \
        --implementation "$impl" --audit --output-dir "$run/$impl" || break
    (cd "$run/$impl" && PYTHONMALLOC=debug python -m pytest -q -rs \
        tests/test_kernel.py tests/test_native_hardening.py) || break
done
```

Check that all three builds and tests passed before measuring:

```bash
python dev/benchmarks/bench_kernel.py \
    --checkout "$run/rust-ffi" --baseline "$run/c" \
    --variant "pyo3=$run/rust" \
    --expect current=rust-ffi --expect baseline=c --expect pyo3=rust-pyo3 \
    --require-native --require-abi3 --cold-no-site \
    --items 1000000 --repeat 9 --cold-repeat 7 --full \
    --output "$run/results.json"
```

The new preflight starts fresh interpreters before expensive measurements,
verifies selection, ABI, expected implementation and lazy loading, and includes
warnings and import failures in the diagnostic. A wheel build alone does not
populate an in-place checkout. The report records the actual loaded binary,
binary sizes and hashes, build configuration and source hashes, paired trial
samples within each checkout, and separate cold interpreter timings. The
checkout-to-checkout comparison is not itself randomized/paired: compare
medians and distributions, and repeat in different checkout orders if needed.

Each build directory contains `native-build.json` with binary and source hashes,
compiler flags and Cargo.lock hash. Send results.json and the three manifests;
large Cargo target directories are unnecessary. If a build or parity test fails,
send the diagnostic rather than proceeding to timing. For future profiling, use
identical source, exact Python minor, compiler options and native identity.

## Release API audit (initial pass)

* Fix valid large iterables that overflow `len()` or `__length_hint__()`. Treat
  an unrepresentable inferred length as unknown, not a reason to abort valid
  iteration. Preserve arbitrary-precision totals supplied explicitly or by a
  usable hint. Do not introduce fragile introspection into range/map internals.
* The configured ordered mapper now defers `Executor.submit` exceptions to
  their input position, as it does worker and source errors. The legacy manager
  mapping API and unordered mapping continue to fail upon observation.
* Retain the two canonical public abstractions, context-free iteration and
  mapping, standard composition, explicit lifecycle guarantees, and one
  preferred presentation selector. Existing compatibility names are not
  removed in this tranche.
* Do not switch the default presentation policy or package version until the
  explicit M10 migration pass. Standalone Rich selection, exact legacy alias
  policy, static typing, and external compatibility testing still need review.

## Remaining release gates

The prior stable-ABI wheel smoke run across Python 3.10--3.14 is recorded as
user-provided evidence. Independent ABI symbol audit remains a separate gate
unless its successful output is captured; manylinux/musllinux, Windows and
macOS qualification are still open. Rust remains experimental until tested and
measured. Release workflow and wheel publication, default auto-mode migration,
final import/runtime benchmarking, public API/compatibility review, and docs
and LLM usability validation remain M10 tasks. No version bump or publishing
is part of this overlay.

## Local validation for this tranche

* CPython 3.13.5, both ABI3 C extensions: 590 passed, 9 skipped, including
  doctests using the previously supplied xdoctest source.
* Targeted release, kernel, native hardening and mapper tests: 98 passed.
* Three-checkout C/C/C smoke run: selected each expected native implementation
  and recorded cold and warm timings; missing binary and wrong identity fail
  preflight. This is a harness validation, not a Rust performance result.
* The two opt-in dirty-wheel tests and other optional tests account for skips.
* No Rust compiler, Cargo, or dependency-network access was available; neither
  the new direct-FFI variant nor the updated PyO3 ABI3 build was compiled here.
