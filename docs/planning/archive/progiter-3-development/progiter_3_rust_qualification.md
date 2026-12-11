# M10d: Maintained minimal-runtime Rust wheel

## Evidence and scope

The uploaded M10c run on toothbrush (Intel i9-11900K, conventional CPython
3.13.13, Rust 1.100.0) establishes the viability of the speed-profile `no_std`
crate: 13,872 bytes, approximately 5.16 KiB compressed, 74/74 parity tests,
strict ABI3 audit, and one unchanged binary tested on CPython 3.10--3.14.
The stripped C control is 23,680 bytes. The median of 18 workload overhead
ratios was approximately 0.923; this is screening evidence, not a formal
statistical equivalence test. The measured package import remains lazy.

The source lock in `native/rust/ffi-source-lock.json` is extracted from that
run's `nostd/native-build.json`; its Cargo.lock is from `modern-Cargo.lock`
with only the root package name changed. That lock pins the real registry
transitive dependencies. Do not substitute a freshly resolved graph during
release builds. The four-file transformation removes unused thread-attachment helpers; review the entire transformation at any dependency upgrade.
The lock does not prove authenticity of a malicious user-provided archive;
Cargo still verifies registry package checksums. No vendored or downloaded
third-party source is added to this overlay.

## Implementation choice

The measured raw kernel was moved to `native/rust/src/raw.rs` and both
historical FFI developer crates reference the same file. Changes to its
behavior are limited to using `checked_add` instead of a guarded `+=` and
rejecting an impossible null `tp_free` slot before transmuting it. The
private kernel ABI, Python API, scheduling, and loading thresholds remain
unchanged. Keep the C implementation independent for differential tests.
High-level PyO3 remains a historical benchmark only. See `native/README.md`
for the safety contract, build commands, and limitations.

Explicit `PROGITER_BUILD_NATIVE=rust` produces an ABI3 wheel on Linux, from
checkout or sdist. Pure Python is still the default; legacy `=1` and explicit
`=c` select the C reference. An unavailable Rust toolchain or a failed source
hash/ABI/runtime check is a build failure rather than silent C substitution.
The wheel staging hooks remove stale binaries and generated Rust notices;
Rust wheels include the actual copied dependency license text and build
provenance. This is not a portable wheel publication workflow yet.

## Gate before changing default native build selection

1. Build the Rust wheel from an sdist, strictly audit its ABI, and run the
   installed kernel/hardening/release contract suites under the debug allocator.
2. Load the same wheel across 3.10--3.14 using `verify_abi3.py --expect rust-nostd`;
   verify the hash is unchanged. Do not rebuild for each interpreter.
3. Rebuild C and Rust in fresh isolated checkouts, compare with `bench_kernel.py`
   (`--require-native --require-abi3 --expect ... --full`). Confirm the refactor
   did not regress the measured 13 KiB footprint or iteration speed.
4. Test Rust/native/pure switching in the same contaminated staging tree,
   source distribution completeness, panic-free reachable data paths, and
   dependency license notices. Review compiler core/toolchain notices.
5. Qualify subinterpreters, sanitizers, Linux ARM64, portable Linux tags,
   macOS, and Windows. Conventional CPython only; free-threaded uses Python.
   No publication until the selected release platforms pass their gates.

## Remaining limitations

The Rust toolchain is unavailable in the assistant's local environment;
this refactor is not claimed to be compiled there. The original M10c proof
of execution applies to the experiment binary, not the new production wheel.
The fatal panic/heap-allocation tripwire deliberately terminates on an
internal invariant failure and cannot recover a panic. No claim of total
memory safety or absence of internal panic is made. The dependency lock
and exact source checks improve reproducibility, not bit-identical output
across arbitrary Rust versions, linkers, or global Cargo configurations.
The final native release decision is contingent on real wheel evidence.
