# Maintained native accelerator (qualification stage)

The speed-profile `no_std` Rust ABI3 kernel is the intended maintained binary
implementation. The independent C implementation is retained for behavioral,
performance, and size comparisons. Python remains the mandatory fallback.
No native wheels are published by this change.

From a conventional 64-bit CPython environment with Cargo/rustc (Linux also
requires readelf; macOS requires otool and nm; Windows requires the MSVC
toolchain):

```bash
python native/build_inplace.py --implementation rust
python -m build --wheel -C native=rust
```

`PROGITER_BUILD_NATIVE=0` (default) is compiler-free; `=c` is the reference;
`=1` remains the historical C alias during qualification. An explicit Rust
build fails if prerequisites or the ABI/runtime checks fail. It never silently
selects C. Set `PROGITER_NATIVE_OFFLINE=1` to require a populated Cargo cache.

The crate uses upstream PyO3 FFI 0.29.0, not high-level PyO3. The source lock
records the exact upstream and transformed file hashes from M10c on toothbrush.
A fresh isolated copy removes only the unused thread-attachment wrappers; no
shared Cargo registry files are changed. Cargo builds the committed dependency
lock with `--locked`. Upgrading any dependency requires deliberate lock/hash
review and requalification. The lock's root package was renamed when the
production crate was separated; its dependency versions/checksums are unchanged.
Rust 1.100.0 is the tested reference; a minimum supported compiler version is
not yet established. Local Cargo configuration/toolchain/linker still affect
build bytes; this is source/graph reproducibility, not a bit-reproducible build.

The optional native binary is loaded only by eligible synchronous iteration.
Private kernel ABI 1, Python ABI cp310-abi3, lazy-loading thresholds, and the
Python engine are unchanged. The shared raw source lives in `rust/src/raw.rs`;
the developer Rust controls reference it, rather than maintaining forks.

## Safety invariants

- Conventional CPython only, with attached threads and the GIL held. Public
  loader rejects free-threaded and other implementations; direct use of the
  private extension on unsupported interpreters is outside the contract.
- CPython allocates and zeros heap-type storage. The Rust `repr(C)` payload
  contains only integer and raw pointer fields after the object header;
  `PyType_FromModuleAndSpec` and GC slots handle allocation and lifetime.
- Non-null stored object pointers own one reference; temporary `Owned` values
  release it with `Py_DecRef`. Publish replacement pointers before releasing
  old ones, because decref may execute Python. GC traverses owned references
  including heap types. No Rust reference to mutable Python-owned memory
  survives a potentially reentrant Python call.
- The `running` guard prevents recursive `next`/`send` on the same kernel.
  State fields are re-read after callbacks/source advancement. Arbitrary
  integer overflow and non-exact-int counts use Python arithmetic. Native
  increment is checked even in a profile with overflow checks enabled.
- `tp_free` is obtained using the stable slot API; null is an internal
  invariant failure rather than an invalid function-pointer conversion.
- Python errors return through the C API. There is no Rust allocation in the
  expected path; the panic handler and allocation tripwire deliberately use
  `Py_FatalError` for internal violations. Panic abort is not a recovery
  mechanism. No Rust unwinding crosses the C ABI. No broad claim of memory
  safety follows merely from using Rust; raw FFI needs review and tests.

## Distribution and qualification

PEP 621 metadata, dependency declarations, and the PEP 517 backend are declared in `pyproject.toml`. Legacy dependency declaration files have been removed; generated CI lock exports remain in `requirements/locks/` and are not read by the build backend.
The in-tree backend adapts setuptools' build hooks; no `setup.py` is needed.
`-C native=rust` (or `c` / `none`) overrides the legacy environment variable.
Use a pure editable install plus the developer in-place helper if needed;
native editable builds are rejected explicitly. The sdist is always portable
and includes the backend and native sources. `MANIFEST.in` lists source inputs
outside the importable package. Setuptools is bounded below version 83 because
the adapter uses its non-public `_BuildMetaBackend` hook; widen only after
build qualification. No packaging code is imported by ProgIter.

The Rust build copies actual dependency license files and build provenance
into the wheel's private `_native_licenses` directory. They are not imported
at runtime. The compiler-free and C reference wheels omit those generated
files. Review Rust toolchain notices and final distribution obligations before
publishing. Native qualification runs through Xcookie-generated checks.yml
and does not publish. M13 adds host build candidates for Linux ARM64, macOS
arm64/x64, and Windows x64, plus portable manylinux/musllinux x64/ARM64 builds.
These are candidate targets until their real CI runs succeed. See
[distribution policy](../docs/native_distribution.md) for activation gates.
The measured M10c experiment passed CPython 3.10--3.14 on Linux x86-64.
At the green revision `0a33052`, SourceChecks also qualified the maintained
Linux Rust wheel and C reference wheels on Linux, macOS, and Windows across
3.10--3.14. Final release-candidate performance, native 3.15, Rust portability, sanitizer/subinterpreter evidence,
and licensing remain outstanding. See the [active roadmap](../docs/planning/roadmap.md).
