# M9d: Stable ABI as a native release requirement

## Decision

All native implementations, including developer-only C and Rust probes, must
compile against the CPython 3.10 Limited API. The package already requires
Python >=3.10. An ABI3 binary reduces the distribution matrix to one wheel
per OS/architecture/platform baseline, rather than per CPython minor. This is
an ABI policy, not a promise that all future CPython releases have been tested.
Retain the dependency-free pure Python wheel as an independent release path.
Do not load a binary at package import, and retain the existing lazy selection
thresholds and `PROGITER_DISABLE_NATIVE=1`. No public API or default output
changes. Do not publish native wheels until qualification is complete.

The stable ABI for ordinary GIL-enabled CPython (`abi3`) does not cover
free-threaded builds. PEP 803 specifies `abi3t` starting with CPython 3.15;
this is a distinct future target requiring a thread-safety and API-layout
audit. Keep the Python fallback on free-threaded CPython and non-CPython
interpreters. Do not ship version-specific wheels to fill that gap. Isolated
subinterpreter use remains outside the qualified native support envelope.

References: [CPython stable ABI](https://docs.python.org/3/c-api/stable.html),
[PEP 803](https://peps.python.org/pep-0803/),
[PyO3 distribution](https://pyo3.rs/main/building-and-distribution),
[abi3audit](https://github.com/pypa/abi3audit).

## Implementation

- C: compile both native sources with `Py_LIMITED_API=0x030A0000`. Replace
  direct type-layout `tp_free` access with `PyType_GetSlot`; replace
  `Py_XSETREF` with equivalent reference replacement. M9a research probe
  types are now heap types via `PyType_FromModuleAndSpec`, with per-module
  type state and heap-type reference cleanup. This may change historical
  probe timings; use the new builds and identify them in reports.
- The production C module omits module slots introduced after 3.10. Do not
  conditionally emit a newer slot based on build-host headers: that would
  break older runtime imports. Ordinary GIL-based use remains the only
  native target. The existing Python loader guards unsupported runtimes.
- Setuptools: `py_limited_api=True` **and** `bdist_wheel.py_limited_api=cp310`.
  Compiling against the Limited API, a stable extension suffix, and a stable
  wheel tag are separate requirements. Windows uses the stable `python3.dll`
  link path supplied by setuptools; validate this in CI. A successful
  explicit in-place rebuild removes obsolete version-specific private module
  artifacts so that Python cannot prefer them over the new stable binary.
- Rust: the pinned PyO3 dependency uses `abi3-py310`; keep the same private
  interface and add the Python ABI marker. The comparison builder uses
  `.abi3.so` (`.pyd` on Windows), rather than the host-specific EXT_SUFFIX.
  `Cargo.lock` is from the user's successful M9c build, verified against its
  manifest SHA-256. Build with `--locked`; if enabling the new feature changes
  dependency resolution, inspect the lockfile delta and update it deliberately.
  The Rust stable-ABI variant has not been compiled in this environment.
- Both production implementations expose `KERNEL_ABI=1` (internal engine
  protocol) and `PYTHON_ABI='cp310-abi3'` (build policy). The lazy loader rejects
  older binaries missing the marker. These declarations alone are not a proof
  of ABI compatibility; require compiler restrictions and symbol auditing.
- `check_wheel.py` checks filename, internal tags, binary count and stable
  suffix. `--native --audit` requires `abi3audit --strict`; never silently
  skip the audit. It is an independent development tool, not a dependency.
- `verify_abi3.py` unpacks a trusted wheel once, runs fresh isolated Python
  interpreters with no compiler or rebuild, checks actual native selection,
  overflow, lazy imports and lifecycle, and records identical binary hashes.
- Native CI builds on 3.10 once per OS, audits the wheel, then installs and
  tests the unchanged artifact on 3.10 through 3.14. Add future interpreter
  versions to testing, not the wheel build matrix. This workflow is a manual
  qualification workflow, not a release/publishing workflow. Linux wheels
  built locally are not yet manylinux-qualified; platform repair, additional
  architectures and xcookie release integration remain separate gates.

## Evidence from toothbrush (M9c, before the ABI migration)

User-provided `m9c-rust-vs-c.json`, SHA-256
`2d0fa0382dcc17430452e32a0780447481f402627fda70d3ebbe3186123c04b7`.
Both implementations actually selected the native kernel; the report records
CPython 3.13.13, i9-11900K, one million range items, nine paired trials.

| Policy | C overhead (ns/item) | Rust/PyO3 overhead (ns/item) |
| --- | ---: | ---: |
| Automatic | 34.14 | 58.99 |
| Homogeneous | 14.53 | 39.97 |
| Fixed256 | 20.60 | 46.36 |

Median direct extension load: 120.3 us C, 313.3 us Rust. These are not ABI3
measurements. Current safe PyO3 candidate does not meet the performance target;
retain C as the production candidate. Rust is still a valid research path,
particularly a narrower FFI boundary, but don't sacrifice performance or
stable ABI for language preference. Re-run after the ABI change.

The uploaded M9c import report also verifies lazy-manager import: median
15.417 ms (M9b) versus 7.262 ms (M9c), excluding site initialization.

## Local M9d measurements

`progiter_3_stable_abi_reference.json` contains raw samples. CPython 3.13.5,
AMD EPYC 9V74, GCC, 300,000 range items, seven paired measured trials per
checkout, separate processes. Three cold repetitions are exploratory only.

| Policy | M9c C (ns/item) | M9d ABI3 C (ns/item) |
| --- | ---: | ---: |
| Automatic | 35.20 | 34.57 |
| Homogeneous | 15.09 | 15.68 |
| Fixed256 | 22.32 | 22.53 |

No material steady-state penalty observed in this sample; no claim of a
speedup. Direct extension loading medians were 140.7 us vs 177.8 us with only
three samples. Ordinary import remains lazy. Local wheel sizes: native
87,419 bytes, pure 66,298 bytes (source content included). Both wheel tag
and content checks passed; the same native wheel passed smoke tests on two
local executable paths, both CPython 3.13.5. Full suite with compiled C
production and probe modules: 578 passed, 7 skipped. Independent symbol
audit, actual cross-minor testing, Rust abi3 compilation, and platform CI
are outstanding. Linux `nm` inspection and successful limited-API compilation
are useful preliminary evidence, not substitutes for abi3audit.

## Reproduction on local hardware

From the repository root in an activated environment:

```bash
uv pip install 'setuptools>=77' build wheel abi3audit
PROGITER_BUILD_NATIVE=1 python setup.py build_ext --inplace --force
python -m pytest -q progiter tests
out="$HOME/progiter-benchmarks/$(hostname)-$(python -c 'import platform; print(platform.python_version())')"
mkdir -p "$out"
PROGITER_BUILD_NATIVE=1 python -m build --wheel --no-isolation --outdir "$out/abi3-wheel"
python dev/benchmarks/check_wheel.py "$out"/abi3-wheel/*.whl --native --audit
python dev/benchmarks/verify_abi3.py "$out"/abi3-wheel/*.whl --output "$out/abi3-smoke.json"
```

The same wheel can be tested with multiple existing interpreter executables;
use actual paths on the machine, e.g.:

```bash
python dev/benchmarks/verify_abi3.py "$out"/abi3-wheel/*.whl \
    --python /path/to/python3.10 --python /path/to/python3.13 \
    --python /path/to/python3.14 --output "$out/abi3-cross-version.json"
```

Compare against M9c's previously built version-specific C directory without
rebuilding it. This preserves the original benchmark baseline:

```bash
python dev/benchmarks/bench_kernel.py --baseline "$out/m9c-c" \
    --require-native --cold-no-site --items 1000000 --repeat 9 \
    --cold-repeat 7 --output "$out/m9d-abi3-vs-m9c.json"
```

To rebuild the optional historical developer probe:

```bash
python dev/benchmarks/build_native_probe.py --output-dir "$out/native-abi3"
PYTHONPATH="$out/native-abi3${PYTHONPATH:+:$PYTHONPATH}" \
    python -m pytest -q progiter tests
python -m abi3audit --strict --assume-minimum-abi3 3.10 "$out"/native-abi3/_progiter_probe.abi3.so
```

For the new stable-ABI Rust comparison (Linux, fresh output directories):

```bash
python dev/benchmarks/build_rust_kernel.py --implementation c --output-dir "$out/m9d-c"
python dev/benchmarks/build_rust_kernel.py --output-dir "$out/m9d-rust"
python -m abi3audit --strict --assume-minimum-abi3 3.10 "$out/m9d-rust/progiter/_native.abi3.so"
(cd "$out/m9d-c" && python -m pytest -q tests/test_kernel.py tests/test_native_hardening.py)
(cd "$out/m9d-rust" && python -m pytest -q tests/test_kernel.py tests/test_native_hardening.py)
python dev/benchmarks/bench_kernel.py --checkout "$out/m9d-rust" --baseline "$out/m9d-c" \
    --require-native --require-abi3 --cold-no-site --items 1000000 --repeat 9 \
    --cold-repeat 7 --output "$out/m9d-rust-vs-c.json"
```

Upload just the JSON reports, not Cargo target directories. Keep the existing
M9c full-API measurements as historical references, not release candidates.

## Dirty-checkout packaging regression

Toothbrush exposed a wheel with both `_native.abi3.so` and the obsolete
`_native.cpython-313-x86_64-linux-gnu.so` from the reused setuptools build
library. An in-place cleanup alone does not clean the build tree. Exclude
local binary artifacts from package data and sdists, clear private kernel
artifacts from the selected build library and wheel staging directory, and
validate the binary contents before the wheel is archived. Preserve local
in-place binaries on ordinary wheel builds. The wheel checker remains a
separate independent gate.

Run the opt-in packaging regression (requires setuptools and a compiler):

```bash
PROGITER_TEST_WHEEL_BUILD=1 python -m pytest -q -o addopts='' tests/test_abi3.py
```

The tests contaminate an isolated checkout with stale source, egg-info,
build-library and wheel-staging artifacts, then build native and pure wheels
repeatedly in the same directories, check their contents, smoke-test the
native wheel, and verify the source distribution excludes binaries.
