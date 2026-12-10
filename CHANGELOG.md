# Changelog

We are currently working on porting this changelog to the specifications in
[Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased - ProgIter 3 development]

### Pyproject-only build and Xcookie qualification (M10e)
* Remove the root setup.py. Move dependency and extra declarations into
  PEP 621 without changing their contents. Use a PEP 517 in-tree backend,
  explicit `-C native=rust/c/none` selection, and a wheel-based in-place helper.
  Preserve the universal sdist, pure default, strict ABI3 staging checks, and
  legacy environment aliases. Native editable builds are explicitly rejected.
* Move native qualification into Xcookie source-check declarations and a local
  build-once/test-same-wheel script. Keep native artifacts outside publishing.
  Xcookie generates checks.yml; remove the old handwritten native-ci.yml.

### Maintained Rust native wheel qualification (M10d)
* Move the direct FFI kernel to one shared native source, preserve the C
  reference, and add a Linux-only opt-in Rust ABI3 wheel build. Keep pure
  Python the default and `PROGITER_BUILD_NATIVE=1` the legacy C alias.
* Pin the qualified Cargo dependency graph and exact upstream/transformed
  FFI source hashes; build in isolation, check runtime linkage and smoke
  test before staging. Copy dependency notices and build provenance into
  Rust wheels only. Add explicit checked integer arithmetic and a null-slot
  invariant check; document the raw FFI ownership and fatal panic policy.
* Qualify the same Rust wheel across CPython minors without publication.
  See `native/README.md` and `docs/planning/progiter_3_rust_qualification.md`.

### Minimal-runtime Rust experiment (M10c)
* Add an isolated no_std raw FFI candidate using a pinned and narrowly
  scoped PyO3 FFI 0.29.0 dependency, with no changes to the iteration algorithm.
* Compare the historical Rust reference, modern std controls, and no_std at
  the same compiler settings. Audit the ABI, record linker maps and runtime
  metadata, and optionally verify the identical binary across Python minors.
* The no_std panic and Rust heap-allocation policies are experimental and
  fatal on internal violations. The production C extension is unchanged.

### Rust footprint experiment (M10b)
* Keep the direct stable-ABI Rust candidate separate from high-level PyO3;
  compare the pinned FFI-only dependency configuration with the historical
  build. Retain the C implementation and the PyO3 implementation as controls.
* Add isolated, ABI-audited compiler-profile sweeps with mandatory parity
  tests, stripped C controls, binary section and compressed payload reports,
  and shuffled benchmark order. Panic-abort profiles are experimental.
* Verify the same selected checkout binary (or wheel) across Python minors
  and check its hash and expected implementation.

### Release audit and Rust experiment (M10a)
* Keep valid very large iterables usable when Python's len() or a length hint
  overflows. Unknown totals remain supported; explicit arbitrary-precision
  totals and usable integer hints are preserved.
* Deliver ordered mapper submission failures at their input position, just as
  for worker and source failures. Earlier successful results remain visible.
* Add an experimental direct-FFI Rust kernel with cp310-abi3, preserving the
  original PyO3 kernel and production C kernel for comparisons. Add early
  native benchmark preflight, named comparison variants, implementation and
  binary identity checks, and additional native parity regressions. The new
  Rust source requires compilation and qualification before any adoption.

### Stable ABI native policy (M9d)
* Prevent stale in-place and staged extension binaries from leaking into
  native or pure-Python wheels and source distributions; validate staged
  wheel contents before archiving.
* Target CPython 3.10's Limited API for the C accelerator and developer C
  probe, and enable PyO3's abi3-py310 feature for the experimental Rust kernel.
  Native wheels must carry cp310-abi3 tags; pure wheels remain py3-none-any.
* Rebuilds remove obsolete version-specific in-place extension files after a
  successful build. The lazy loader checks the new Python ABI marker.
* Qualify one unchanged native wheel per platform across CPython minors, with
  strict symbol audit and wheel-structure checks. Add a local same-wheel
  smoke-test tool and record the stable ABI performance comparison. See
  `docs/planning/progiter_3_stable_abi.md`.

### Performance and native hardening (M9c)
* Import the manager lazily while preserving public names, typing and identity.
  Standalone iteration no longer imports the manager or concurrent.futures.
* Check the private native ABI at first eligible use. Stale or incompatible
  native modules warn and fall back to Python; rebuild M9b binaries.
* Add native reference/GC stress tests, wheel tag checks, an opt-in native CI
  matrix and a separately built experimental Rust/PyO3 kernel. Rust is not
  yet validated or selected for distribution. Add import and native comparison
  tools. See `docs/planning/progiter_3_native_hardening.md`.

### Performance (M9b, experimental integration)
* Use a shared slotted Python hot state for built-in synchronous iterators.
  Optional CPython integer-backed acceleration uses the same engine and
  restores portable state on completion or interruption. No runtime dependency
  or required compiler; native wheels require an explicit build opt-in.
* Load the native module lazily, only for eligible work; use Python for cold
  unknown-length or small tasks. `PROGITER_DISABLE_NATIVE=1` forces Python.
  Add startup and warm-kernel benchmark tooling and integration parity tests.
  See `docs/planning/progiter_3_native_integration.md`.

### Development tooling
* Add a reproducible paired-trial performance matrix, optional developer-only
  CPython native iteration experiments, deterministic candidate parity tests,
  and reference measurements. No installed runtime changes. See
  `docs/planning/progiter_3_performance.md`.

### Added
* A dependency-free width-aware renderer for explicit `mode='terminal'` and
  interactive `mode='auto'`: compact ASCII progress bars, IEC byte counts and
  rates, readable durations, Unicode-aware clipping, and explicit final
  outcomes. Optional `ncols` fixes the width; otherwise size is queried from
  the destination stream at display time. Legacy, log, JSONL, and the
  historical default selection remain unchanged. See
  `docs/planning/progiter_3_terminal.md`.

### Changed
* Plain ProgIter has explicit observed lifecycle status and lazy manual start.
  Repeated begin/close calls during the appropriate lifecycle are idempotent;
  reuse after termination requires reset(). Partial closure and observed
  failures no longer masquerade as completion. Disabled iteration remains a
  pass-through. See `docs/planning/progiter_3_lifecycle.md` for the contract and
  intentional compatibility changes.
* Dynamic totals and changes to plain rendering options no longer leave stale
  message templates. Positive verbosity no longer overrides explicit disable.

### Added
* Manager backend conformance tests and a shared immutable internal progress
  snapshot. Opt into silent measurement with
  `ProgressManager(backend='none', measure=True)`.

### Changed
* Rich and null manager tasks now use the same ProgIter measuring engine.
  Rich rate, ETA, elapsed time, count and status are based on engine samples;
  manager context exit finalizes unfinished tasks and reset permits a new run.
  Disabled manager tasks are non-measuring pass-throughs, consistent with the
  standalone disabled path. Disabled public managers do not import Rich.
  See `docs/planning/progiter_3_shared_engine.md` for migration details.

### Added
* Opt-in `mode='log'` for standalone and plain-managed tasks: sparse,
  append-only start/progress/outcome records, sanitized descriptions and
  extras, and cooperative no-count-change observations. `mode='auto'`
  selects log for non-TTY streams and the existing terminal renderer for
  TTYs (except TERM=dumb). The historical default is unchanged.
* `PROGITER_MODE`, `PROGITER_MIN_INTERVAL`, `PROGITER_MAX_INTERVAL`, and
  global `PROGITER_DISABLE` configuration. Explicit log settings take
  precedence over the environment; global disable overrides enabled tasks.
  Added fake-clock, captured-output, PTY and backend conformance tests, plus
  deterministic output-budget benchmarks. See `docs/planning/progiter_3_log_mode.md`.

### Added
* Offline API discovery via `python -m progiter --help`, `--examples`, and
  `--version`; the bundled quick reference is also included in Sphinx docs.
  README and guide Python examples are tested directly, including lifecycle
  and captured-output usage. Public iterable and manager factory annotations
  preserve item types; `set_postfix` exposes `refresh` in its signature.
* Versioned offline LLM usability task corpus with executable reference
  oracles. See `docs/planning/progiter_3_discoverability.md` for validation
  and outstanding model/static-type evaluation work.

### Added
* Public immutable `ProgressSnapshot` and `ProgressEvent`, with explicit
  count/timing freshness, task/run identity, parent links, unit and scalar
  metadata. `snapshot()` observes without rendering or modifying scheduling.
* `mode='jsonl'` / `PROGITER_MODE=jsonl` and optional synchronous `event_sink`
  callbacks for all measuring backends, including silent measurement. JSONL
  uses the existing sparse log emission policy and a versioned strict schema.
  See `docs/planning/progiter_3_events.md` for lifecycle and wire semantics.

### Changed
* Default homogeneous='auto' continuously adapts a bounded clock-probe gap
  instead of classifying the first five iterations once. Statistical rate
  samples are decoupled from cheap clock probes and display scheduling.
  Set `max_probe_items` / `PROGITER_MAX_PROBE_ITEMS` (default 16) to tune the
  latency/overhead tradeoff. Explicit homogeneous and fixed-frequency modes
  remain available. The bound is in items, never a wall-clock guarantee.
* Removed the first-display flag check from the fast per-item path and
  unnecessary frequency adjustment from the explicit per-item path.
* Zero-count manual observations update elapsed time without replacing the
  last rate sample across all renderers. A positive `eta_window=1` now uses
  the last interval instead of producing a permanently zero rate.
* Added deterministic scheduling/ETA simulation and a real runtime probe-gap
  sweep. The rolling rate estimator remains the default; see
  `docs/planning/progiter_3_scheduler.md` for measurements and tradeoffs.

### Added
* Async iteration and async task/manager contexts use the same lifecycle and
  measuring engine. Observed asyncio cancellation is distinct from failure;
  configured sources that were never entered are not reported as exhausted.
* Owner-driven `ProgressManager.map` supports thread pools, spawned process
  pools, and borrowed executors, ordered/unordered results, bounded outstanding
  work, and cooperative idle polling. Progress counts successful observed
  futures; early closure cancels queued jobs without shutting down borrowed
  pools. No worker mutates progress state.
* `ProgressManager.write` routes messages through the manager's renderer;
  repeated nesting of the same manager no longer closes its outer scope.
  See `docs/planning/progiter_3_composition.md` for ownership and limitations.

### Added
* `ProgIter.collect_updates()` creates a thread-safe pending
  counter for manual tasks. Only the owner drains into the shared engine;
  callbacks and rendering remain owner-side. A counter seals on close or
  delivery failure and cannot update a reset or terminated run.
* `ProgIter.wrap_stream(file)` counts returned read/write transfers on a
  borrowed binary or text stream, including short and nonblocking I/O.
  File lifetime remains the caller's responsibility.
* Opt-in `log_compact=True` suppresses only the initial text log record for
  short tasks, reducing high-fan-out output without hiding started-task
  outcomes or changing event/JSONL delivery. See
  `docs/planning/progiter_3_manual_adapters.md` for contracts and benchmarks.

### Added
* `progiter.concurrent.ProgressMapper` configures execution and progress once,
  then accepts only the function and one or more input iterables in `map()`
  or `map_unordered()`. Ordered mapping delivers worker/source exceptions in
  input order; the legacy `ProgressManager.map()` retains its old signature
  and fail-on-observation semantics. Both share the bounded executor engine.
* `mode='silent'` for standalone and managed progress; `ProgressManager(mode='rich')`
  selects optional Rich. Existing backend arguments remain supported. The old
  default presentation remains unchanged. Rich and null task `mode` values
  now identify their actual presentation.

### Changed
* Prefer context-free iteration, manual close, `pm(...)`, and standard Python
  iterator composition in documentation. Implicit Rich display cycles no longer
  accumulate finished rows from previous cycles. Manager defaults for desc and
  total are merged before constructing tasks rather than passing duplicate
  keywords. Silent tasks do not interrupt a visible plain task.
* Usability corpus v4 adds held-out composition cases, a minimal example
  condition, and descriptive syntax metrics. See
  `docs/planning/progiter_3_api_consolidation.md` for decisions and limitations.

## [Version: 2.1.0] - 

### Added
* More TQDM compatibility on ProgIter.

### Removed
* Drop support for Python 3.6 and 3.7

### Fixed
* RichProgressManager now respects enabled=False and verbose=0

## [Version: 2.0.0] - Released 2023-06-11

### Added

* New module: progiter.manager with ProgressManager and RichProgIter


## [Version: 1.3.0] - Released 2023-02-26

### Added

* Percent complete is now shown by default if possible.
* Set extra can now take a callable, which will be executed dynamically right
  before a display occurs.
* Added `show_rate`, `show_eta`, `show_total`, `show_percent` flags for finer
  grained display controls.


## [Version: 1.2.0] - Released 2023-02-21

### Fixed
* homogeneous=False mode now correctly prints messages

### Changed
* Reworked internals of how time and display checks are handled. This has the
  user-facing-effect that messages will not print unless `time_thresh` seconds
  have passed.

## [Version: 1.1.0] - Released 2023-01-13  

### Added
* New argument `homogeneous` which can be set to True to enable a speed
  optimization. Default to `auto`, which uses a heuristic to determine a good
  setting for this in most cases.

### Fixed
* `time_thresh` is now respected when calculating dynamic display updates
* Fixed an issue where sometimes the final message would not display.


## [Version: 1.0.1] - Released 2022-10-07 

### Fixed
* `ProgIter.format_message` returned to its original signature. The
  `ProgIter.format_message_parts` now contains the new signature.


## [Version: 1.0.0] - Released 2022-10-01

### Changed
* `ProgIter.format_message` return value has changed.

### Removed
* Support for Python <= 3.6

### Fixed
* Issue 21

## [Version: 0.1.4] - Released 2021-12-07

### Fixed
* `ProgIter` now correctly checks if it needs to displays a message on every iteration.
* fixed uninitialized `_cursor_at_newline ` variable in `ProgIter`.

### Changed
* `ProgIter.step` now respects update freq, and will not update the estimates
  if too few iterations have passed.

* Added ubelt updates


## [Version: 0.1.3] - Released

* Undocumented


## [Version: 0.1.2] - Released 2021-12-07

### Fixed 
* Setting `total=0` now correctly shows progress as `0/0`


## [Version: 0.1.0] - Released 

### Changed 
* Add CircleCI tests
* Reorganized runtime versus test dependencies
* Reduced import time
* Cleanup some docs
 

## [Version: 0.0.3] - Released

### Added
* Can now inform ProgIter of chunksize to get Hz in items per second instead of chunks per second.

[Version: 0.0.1] - Released

### Added
* Initial version ported from ubelt
## Version 0.1.5 - Unreleased


