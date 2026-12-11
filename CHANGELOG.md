# Changelog

We are currently working on porting this changelog to the specifications in
[Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased - ProgIter 3 development]

### Added

- Append-only log output, automatic terminal detection, a width-aware terminal
  renderer, and silent measurement. JSONL and synchronous event callbacks
  provide versioned structured progress observations. Output mode and timing
  policies can be configured through environment variables.
- Explicit task lifecycle status, immutable snapshots, and run/parent identity.
- Async iteration and task/manager contexts; bounded thread/process execution
  through `progiter.concurrent.ProgressMapper`; owner-drained thread updates
  and borrowed stream transfer adapters.
- Installed quick reference (`python -m progiter --examples`), executable
  documentation examples, and typed iterable/task APIs.
- Optional, lazily loaded CPython 3.10 stable-ABI acceleration. A maintained
  minimal-runtime Rust kernel is available for explicit native qualification builds; an
  independent C reference and the pure-Python implementation remain available.

### Changed

- Manual tasks start lazily; observed exhaustion, partial closure, cancellation,
  and failures are distinguished. A terminal run requires `reset()` before reuse.
  Disabled tasks remain non-measuring pass-throughs.
- Plain, Rich, and silent managers share measurement and lifecycle semantics.
  Use `pm(...)` for managed tasks. Context management is optional when ordinary
  exhaustion or explicit closure suffices; it is needed for deterministic
  cleanup of interrupted iteration and body exceptions.
- Automatic sampling adapts throughout a run, with a configurable item-count
  bound on clock probes. Explicit homogeneous and fixed-frequency modes remain.
  The manager is imported lazily and the native extension is not loaded at
  ordinary package import.
- Packaging uses PEP 621 metadata and PEP 517 build settings in `pyproject.toml`
  without a root `setup.py`. Ordinary installation remains compiler-free.
  Xcookie generates the release, test, and native qualification workflows.

### Fixed

- Dynamic totals and rendering changes invalidate stale presentation state;
  explicit disablement takes precedence over positive verbosity.
- Idle observations do not overwrite the last count-changing rate sample;
  `eta_window=1` uses the last interval.
- Ordered configured mapping delivers failures in input order; huge length
  hints that overflow Python's `len()` do not prevent iteration.
- Cleanup failures preserve original application exceptions; implicit Rich
  display cycles and nested manager scopes have consistent ownership.
- Native build staging rejects stale or incorrectly tagged binaries, and
  release qualification checks the identical wheel across Python minors.
- Dependency lock cutoffs are timezone-independent; subprocess and terminal
  tests work across Linux, macOS, Windows, and PyPy.

### Compatibility and release status

- Default presentation is stream-aware auto: width-aware terminal or sparse
  append-only logs. The destination remains stdout. An omitted manager
  selector no longer auto-imports Rich. Explicit legacy backend selectors
  and mode='legacy' preserve the old policies. See [migration](docs/migration.md).
- Legacy methods and explicit backend selectors remain supported. ProgIter
  is not a complete implementation of tqdm.
- Native wheels are qualified artifacts, not published distributions. The
  release policy is still pure Python. See [native build and safety notes](native/README.md).
- See the [active release roadmap](docs/planning/roadmap.md) for remaining
  gates and the [development archive](docs/planning/archive/progiter-3-development/README.md)
  for milestone decisions and raw historical benchmark reports.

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


