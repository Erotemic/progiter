# M10b: Rust stable-ABI footprint experiment

## Decision and baseline

Prefer Rust for the maintained optional binary implementation, keeping the C
kernel as the behavioral and performance reference. The shared Python engine,
compiler-free fallback, lazy load policy and cp310-abi3 floor do not change.
Production still builds C; this milestone is an isolated developer experiment.
The raw Rust implementation remains an unsafe CPython FFI boundary; a Rust
language choice alone does not establish memory safety.

The M10a report from toothbrush (`results.json`, Intel i9-11900K, CPython
3.13.13) recorded C at 70,520 bytes, raw Rust FFI at 393,512 bytes and high-level
PyO3 at 594,512 bytes. C and Rust FFI had respective median paired overheads of
32.775 and 32.275 ns/item for the empty range default case, 13.568 and 13.066
for homogeneous, and 19.859 and 18.356 for fixed frequency. Both were
cp310-abi3 and independently audited. These are separate-process measurements;
small performance differences do not establish a language ranking.

The size comparison was not normalized for stripping: the C build had debug
information, while the Rust release profile stripped debuginfo. A fresh local
C build (Linux x86-64, CPython 3.13.5, GCC with -O2 -g) was 58,920 bytes before
stripping and 23,320 after `strip --strip-unneeded`. Its code section remained
4,596 bytes. The zlib level-9 compressed payload went from 20,868 to 5,509
bytes. These are local C measurements, not the stripped size on toothbrush.
Compressed bytes are a proxy for the extension's contribution to wheel size,
not total wheel size or resident memory. A fair target must use the stripped
C control from the same machine and record both compressed and raw size.

## Candidate matrix

All raw Rust builds retain the M10a iteration algorithm, except removing an
unused ownership-transfer helper that caused the initial compile error. The
lean build depends directly on pinned pyo3-ffi 0.27.2 (with abi3-py310), rather
than importing FFI through high-level PyO3. The Cargo lockfile retains pinned
versions, with the direct FFI dependency added to its root entry. The original
PyO3 implementation remains available with `--implementation rust`.

| Name | Dependency / Cargo configuration |
| --- | --- |
| baseline | C, strip --strip-unneeded; capture unstripped footprint too |
| wrapper | raw Rust using historical pyo3 re-export; release profile |
| ffi-release | direct pyo3-ffi, original release (thin LTO, O3, strip debuginfo) |
| ffi-stripped | release with strip symbols |
| ffi-fat | stripped, fat LTO |
| ffi-compact | fat, panic abort |
| ffi-compact-s | compact, opt-level s |
| ffi-compact-z | compact, opt-level z |

The default unwind profiles should be considered first for production. Abort
profiles are an experiment: a Rust panic would terminate the Python process.
The raw FFI uses C ABI callbacks; unexpected panics must never unwind into
CPython. No changes to the panic policy of the production C kernel are made.
The experiment is not an assertion that the optimized Rust builds compile or
shrink. Cargo and Rust are not installed in the authoring environment.

## Reproduction

Run from the source repository in the same Python environment used previously.
The sweep requires Cargo, rustc, a C compiler, pytest, abi3audit, and Linux
`strip`; `readelf` is optional but strongly recommended. Output directories
must be new and outside the source tree. Cargo dependencies can use the cache;
`--offline` is available when the locked dependencies are already present.

```bash
out="$HOME/progiter-benchmarks/$(hostname)-$(python -c 'import platform; print(platform.python_version())')"
run="$out/m10b-rust-size-$(date +%Y%m%d-%H%M%S)"
python dev/benchmarks/bench_rust_size.py --output-dir "$run"
```

Each build records the actual feature list and Cargo normal dependency tree,
compiler flags/profile, SHA-256 identities, file bytes and compressed bytes,
ELF sections, needed libraries and dynamic symbol count. It passes strict
abi3audit and an actual native selection smoke test. The kernel, hardening and
release contract tests then run with PYTHONMALLOC=debug before timings.
The sweep refuses environment Cargo profile overrides, and removes
PYTHONMALLOC for timed runs. The benchmark uses the existing full workload
matrix, paired overhead relative to bare loops, randomized within-checkout
order, a seeded shuffled checkout order, cold interpreter samples, and
implementation and ABI identity checks. All output is retained locally:
`results.json`, `summary.json`, `*-parity.txt`, per-candidate `native-build.json`.
The primary benchmark label `current` corresponds to the first requested FFI
profile, recorded as `current_profile_directory` in summary.json.

For a shorter first run use `--quick` (range/empty only) and repeatable
`--profile release --profile fat --profile compact-z`, optionally `--no-wrapper`.
That is screening, not qualification. Full mode runs six workloads and three
scheduling modes. The summary's 10% worst-cell screen is provisional, not a
statistical equivalence test. Repeat finalists with another seed and CPU
conditions before treating small differences as reliable. Compare compressed
size and startup as well as raw bytes; stripping alone may not reduce mapped
code. Do not benchmark unqualified or substituted binaries.

To test an unchanged finalist binary across conventional CPython minors:

```bash
python dev/benchmarks/verify_abi3.py "$run/ffi-fat" --expect rust-ffi \
    --python "$(uv python find 3.10)" \
    --python "$(uv python find 3.11)" \
    --python "$(uv python find 3.12)" \
    --python "$(uv python find 3.13)" \
    --python "$(uv python find 3.14)" \
    --output "$run/abi3-cross-version.json"
```

This is a smoke test with hash verification, not full cross-version parity.
Use the actual selected finalist path instead of ffi-fat if another wins.

## Next decisions after measurements

1. Prefer a profile that passes all parity tests and stays within the C
   overhead budget. Compare the same compiled bytes against the C baseline;
   use multiple benchmark runs rather than treating a single median as proof.
2. Inspect code, readonly data, unwind, dynamic and relocation sections before
   changing implementation. Investigate what standard-library machinery is
   linked. If size optimization costs iteration performance, consider
   size-oriented cold functions and retaining speed optimization on the hot
   iterator slot. Use section reports to choose the next experiment.
3. If the residual footprint is dominated by Rust std, explore a narrowly
   scoped no_std extension with audited, maintained stable-ABI bindings. The
   pinned pyo3-ffi crate currently depends on std. Do not handwrite a parallel
   CPython ABI or silently remove unwind support just to reach a byte target.
   A no_std experiment must address panic/allocator/linker and cross-platform
   contracts and be compared independently, not substituted into production.
4. Before switching production, complete unsafe-code audit, stress tests,
   cross-version smoke and full parity, platform wheel qualification and
   packaging. Preserve the compiler-free wheel and no eager native import.

## Local validation boundaries

The Python tooling and C control can be tested without Rust. The local
compiler is not the user's compiler; the exact Rust candidates, locked Cargo
resolution, strict abi3audit checks and Rust performance/footprint results must
be exercised on the developer machine. No Rust size reduction is claimed from
source configuration alone.
