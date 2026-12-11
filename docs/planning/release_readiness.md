# ProgIter 3 release readiness and evidence ledger

Snapshot: 2026-12-10. This is a maintainer checklist, not a new implementation
or publication authorization. Scope and priorities are in [roadmap](roadmap.md);
performance methodology is in [competitive evaluation](competitive_evaluation.md).
Use fresh evidence at each candidate; record exact commands, source revision,
artifact SHA-256, environment, result/link and any accepted limitations. Mark
items complete only after the named acceptance test or review is actually done.

## 1. Baselines and known blockers

- [x] Green historical source + pure matrix at `0a33052` (before M12/M13):
  [PurePyCI](https://github.com/Erotemic/progiter/actions/runs/48684792597),
  [SourceChecks](https://github.com/Erotemic/progiter/actions/runs/48684792643).
- [x] Consolidation and typing repair incorporated in `be554b0`.
- [x] M12/M13 patches pushed; observed head `3739c814b6499bebc3f51aecaaa7bd6a46f5e06b`.
  Xcookie optional-wheel-routing commit `9435d3381250485565c32243bb044f05d9017e93`
  on `dev/0.5.3`; no push-triggered Xcookie run found when previously checked.
- [x] All 13 [SourceChecks jobs](https://github.com/Erotemic/progiter/actions/runs/48694249988)
  succeeded at observed head, including real Rust portable Linux (x64/ARM64),
  macOS (x64/ARM64), Windows x64, raw Linux development wheels, C reference,
  and dirty-build packaging. Individual sample logs confirm six-interpreter
  qualification and artifact uploads. This establishes job success, not an
  independent review of every artifact or minimum-platform guarantee.
- [ ] Restore ordinary [PurePyCI](https://github.com/Erotemic/progiter/actions/runs/48694250009):
  **23/32 passed, nine failed** at observed head. Checked all nine failing
  logs; each has exactly one reported failing test:
  `tests/test_native_rust_build.py::test_rust_build_tool_missing`. Example
  [Windows Python 3.15 job](https://github.com/Erotemic/progiter/actions/runs/48694250009/job/149677381843).
  Test mocks `sys.platform='linux'` and `shutil.which=None`, but leaves
  `platform.machine()` and related host inputs real. Instead of the expected
  missing-Cargo/conventional-CPython message, the mocked host reaches the
  unsupported-architecture guard. Reproduce the exact fixture mismatch;
  use internally consistent conventional 64-bit CPython host inputs when
  testing missing tools and add separate unsupported-host cases. Preserve
  the production host guard; do not just broaden the assertion or skip
  Windows. Rerun all source and ordinary CI jobs after the repair.
- [x] M14 developer overlay committed in `0bbff75` in the uploaded source
  snapshot at `65bcaad`. Remote CI at that head still needs verification.
  Local full-suite evidence below excludes xdoctest and opt-in native builds.
- [ ] Recover complete toothbrush M14 JSON, identify versions and benchmark
  settings, label under-load data as screening and perform quiet matched
  reruns before labeling regressions. No current release-wheel Rust timings
  or actual model scores have been supplied in the current review.

### Local closure pass after 65bcaad

- The missing-tool fixture now uses internally consistent module-local host
  facts for Linux x86/ARM, macOS ARM and Windows AMD64. Separate tests reject
  32-bit, unsupported machine/OS, PyPy and free-threaded hosts before tool
  lookup. Production native host policy is unchanged. Do not mark the remote
  PurePyCI blocker closed until the repaired head passes on Windows.
- Added `dev/benchmarks/bench_defaults.py` and deterministic regression tests.
  Default CLI file/PTY measurements and randomized interleaved rounds are
  separate from the existing StringIO screening harness. The new adapter set
  includes all named primary rivals; Progressbar2 4.7.1 pure and fast require
  separate verified environments. Actual Progressbar2, alive-progress,
  progress and fastprogress execution remains unverified in this environment.
  The default-service track is not a matched-observation benchmark.
- Local validation on Linux x86_64, CPython 3.13.5: before the patch,
  `python -m pytest -o addopts='' -q tests` passed 517 tests, skipped 92.
  After the patch, the native fixture and benchmark regression files passed
  24 tests, skipped 2 (opt-in builds). A subsequent full-suite run did not
  finish within the execution limit; do not treat the baseline as a new
  full-suite pass. xdoctest and Rust tooling were unavailable. All 13
  hand-written reference oracles passed again (not actual model results).
- Built a pure wheel (70,515 bytes), a developer C `cp310-abi3` Linux wheel
  (91,676 bytes), and sdist; rebuilt a pure wheel from the sdist and checked
  its tags and contents. Both initial wheels installed offline without
  dependencies into distinct clean CPython 3.13.5 venvs. Confirmed lazy
  manager/native imports, exact 20,000-item iteration, final count/status,
  native selection in the C wheel, and Python fallback when disabled.
  The installed pure quickstart CLI ran. This is local build/smoke evidence,
  not strict ABI audit, all-interpreter qualification, or Rust evidence.
- Completed a one-round, 20,000-item default-service screen on actual v2,
  pre-overhaul, pure and C artifacts, plus tqdm 4.67.3, Rich 15.0.0 and
  Click 8.1.8, with redirected files and real PTYs. Exact parity passed.
  A larger million-item run exceeded the execution limit. No quiet-machine
  release estimates follow from the small screen. Rust and the other
  competitors are still unmeasured. Retain the separate raw evidence bundle.
- See [evaluation protocol](../evaluation.md) for exact commands and the
  evidence still required. No performance claims or native publication
  decisions have been made on the basis of these changes.

## 2. M12 closure: correctness, API and compatibility (P0)

- [ ] Test compiler-free installation from actual wheel and sdist on CPython
  3.10--3.15 and supported PyPy; pure package must work without Cargo, compiler,
  optional dependencies, or a `_native` module. Test `PROGITER_DISABLE_NATIVE`
  with a native wheel as well as absent/incompatible optional binaries, including
  lazy manager/native imports and no mandatory background refresh thread.
- [ ] Audit old public signatures, positional argument order, exports, typing
  and aliases against v2.0.0 and pre-overhaul. Test actual examples and a small
  downstream selection (choose representative maintained ProgIter users,
  including the maintainer's own tools; no modifications to downstream repos
  without approval). Record unsupported/private interfaces separately.
- [ ] Verify new `auto` defaults for standalone and manager: TTY, non-TTY,
  TERM=dumb, explicit stream, missing/raising `isatty`, redirected stdout,
  rich-installed and not installed. Test precedence of explicit mode/legacy
  backend, environment, default policy and global disable. Preserve explicit
  legacy rendering, historical backend selectors and stdout destination.
  Audit older formatting-specific options for behavior under auto and explain
  the `mode='legacy'` escape hatch in migration. No extra alias proliferation.
- [ ] Validate lifecycle transitions (including count-at-yield vs manual
  completed work), observed exception identity/cancellation/close, reset,
  unknown/dynamic/large totals, iterator protocol, nested and concurrent
  ownership, stream handling, estimator and event schema. Cover subclass
  overrides, type preservation, garbage collection and unsupported operations.
  Verify disabled pass-through, silent measurement and no hidden worker or
  optional imports. Run fake-clock contracts, PTY/captured logs, and real
  subprocess/thread/process cases across supported interpreters.
- [ ] Run Ty and Pyrefly on the package **and typed consumer fixtures**;
  check mypy/pyright consumers if appropriate. Confirm `py.typed` in wheel,
  generic item types, nullable totals, return-self types and lazy-export
  discovery. Keep defensive runtime conversions where required; document
  intentional warnings rather than suppress substantive errors. Evaluate
  adding optional multi-checker support upstream in Xcookie, not a handwritten
  permanent divergent workflow. No new mandatory typing dependency without
  rationale.

## 3. M13 closure: native distribution (P0 for each published native target)

Rust no_std `cp310-abi3` is the maintained candidate. C remains reference-only;
never route it into the release wheelhouse. See [native distribution](../native_distribution.md)
and `native/README.md` for exact qualification procedures. The pure wheel and
portable sdist are mandatory regardless of the native decision. Do not enable
`publish_wheels` yet merely because source checks passed.

### Qualified build evidence inventory

| Target | CI job at 3739c81 | State |
| --- | --- | --- |
| manylinux_2_28 x86_64 | [149677205063](https://github.com/Erotemic/progiter/actions/runs/48694249988/job/149677205063) | Passed; artifact review pending |
| manylinux_2_28 aarch64 | [149677205036](https://github.com/Erotemic/progiter/actions/runs/48694249988/job/149677205036) | Passed; artifact review pending |
| musllinux_1_2 x86_64 | [149677205198](https://github.com/Erotemic/progiter/actions/runs/48694249988/job/149677205198) | Passed; artifact review pending |
| musllinux_1_2 aarch64 | [149677205174](https://github.com/Erotemic/progiter/actions/runs/48694249988/job/149677205174) | Passed; artifact review pending |
| macOS arm64 | [149677205080](https://github.com/Erotemic/progiter/actions/runs/48694249988/job/149677205080) | Passed; deployment floor pending |
| macOS x64 | [149677205190](https://github.com/Erotemic/progiter/actions/runs/48694249988/job/149677205190) | Passed; deployment floor pending |
| Windows x64 | [149677205214](https://github.com/Erotemic/progiter/actions/runs/48694249988/job/149677205214) | Passed; runtime dependency review pending |

Raw Linux x64/ARM64 host jobs passed but are development artifacts, not
publication targets. C qualified on Linux/macOS/Windows; no need to extend C
publication. The native matrix is configured for CPython 3.10--3.15; sampled
logs explicitly show six interpreters. Inspect all `abi3.json`, installer
selection, binary identity, debug-allocator parity logs and provenance before
claiming a full audited release set. A success badge does not establish
sanitizer, subinterpreter or oldest-platform coverage by itself.

### Qualification and safety ledger

- [ ] Download/archive successful wheel/report/log artifacts before expiry.
  Validate their exact SHA-256, build source and dependency locks, selected
  `rust-nostd` implementation, binary ABI tag, qualification status,
  six interpreter rows, installer selection and final repaired-wheel hash.
  Archive only reviewed artifacts with provenance. Any native optimization,
  dependency, compiler, build or release version change requires fresh
  final-wheel evidence, not reuse of an old qualification report.
- [ ] Pin reviewed Linux policy image digests, Rust toolchain, build tools and
  dependency graph; verify `--locked`, exact FFI transformations and actual
  source/license provenance. Record raw vs auditwheel-repaired bytes and audit
  actual published bytes with strict abi3audit. No version-specific extension,
  accidental native wheel in pure build, or stale build notices.
- [ ] Inspect ELF/Mach-O/PE dynamic dependencies, symbols and tags; test on
  oldest supported glibc/musl, macOS versions/architectures and Windows CRT
  configurations consistent with advertised tags. Verify lower compatible
  manylinux tags emitted by auditwheel rather than assume every advertised
  tag from a repair is appropriate. Choose explicit minimum macOS deployment
  targets. Prefer real runtime smoke/parity on boundary environments. Verify
  install in containers/venvs that do not contain compiler or Rust runtime.
  Unapproved Windows ARM64, free-threaded CPython and other targets remain pure.
- [ ] Run same-wheel behavioral tests using debug allocator, repeated GC and
  exception/close/reset paths, arbitrary-size integer fallback, reference
  ownership/reentrancy, concurrent independent tasks, repeated import/module
  cleanup and subinterpreters where supported. Inspect no_std raw FFI
  invariants, panic/allocation tripwires, GC traversal, refcount replacement
  and stable type-slot calls; use sanitizer/instrumented builds as additional
  evidence, not the published artifact. Test real subinterpreter use or
  explicitly reject unsupported use safely and document scope. Investigate
  allocator/ABI issues instead of assuming Rust implies memory safety.
- [ ] Review final Rust/PyO3 FFI transitive licenses, compiler/core and
  compiler_builtins obligations, generated notices and package license
  metadata. Verify notices match actual sources and ship in the final native
  wheel, but not stale copies in pure wheels. Document approval/review outcome.
- [ ] Compare actual final Rust wheel footprint, import/first-use latency,
  throughput and CPU/peak memory against pure and C on approved platforms,
  plus selected competitor native implementation(s). Confirm performance
  benefit relative to complexity and cold break-even. Use M14 methodology.
- [ ] Decide explicitly whether legacy `PROGITER_BUILD_NATIVE=1` remains C or
  becomes Rust. Prefer preserving its documented compatibility during 3.0
  unless maintainer approves and migration documents the change. `-C
  native=rust` is explicit, and publication uses Rust only regardless of alias.
  Never silently fall back to C for an explicit Rust build request.

### Publishing rehearsal with Xcookie

- [ ] Run upstream Xcookie optional-wheel routing tests, full relevant
  generator/lock/config tests including TOML parsing, native source-check
  generation, and existing purepy/binpy release variants. Exercise invalid
  names/versions/tags, duplicate wheels, missing artifacts, malformed metadata,
  raw Linux tags, unqualified/mismatched binaries and attempted C artifacts.
  The project qualification must gate actual content; generic wheel routing
  cannot substitute for project-specific native validation.
- [ ] Explicitly select approved native targets in `tool.xcookie.ci_artifacts`
  using build/qualification commands, `release=true` and `publish_wheels=true`
  only after the evidence gates. Reject unapproved targets; ensure exact
  version, source, qualification report and wheel hash binding before merge.
  Regenerate workflow from the reviewed Xcookie branch; confirm release jobs
  depend on successful qualification and cannot publish partial/unqualified
  sets by rerunning a subset. Keep universal wheel and sdist in the same
  versioned release; test pure-only configuration separately. GitHub first;
  GitLab optional native routing is not currently supported.
- [ ] Perform no-upload dry run of the exact release build/merge/signing and
  inspect `wheelhouse`, METADATA, RECORD, license files, signatures and
  attestations. Test installs from a local no-index wheelhouse: matching
  conventional CPython selects approved Rust; unmatched/PyPy/free-threaded
  environments select pure without compiling. Test pip and uv, source-only
  install, clean and contaminated staging, explicit native/none selection,
  editable pure and intended native-editable rejection. Rebuild from sdist.
- [ ] Verify Xcookie regeneration is semantically idempotent on a clean copy
  (including explicit UTC lock cutoff, long multiline commands, PEP 621,
  generated lock exports and optional artifacts). Keep pyproject authoritative,
  preserve `uv.lock` and strict CI lock consistency, and avoid unintended
  generated changes. No hand-edited release pipeline drift.

## 4. M14 closure (parallel with M13)

- [ ] Implement and test the expanded competitor adapters, including pure and
  accelerated Progressbar2, alive-progress, Click, progress, fastprogress,
  tqdm and Rich. Reproduce Progressbar2's own published benchmark and compare
  our independent default and matched-service tracks. See the detailed
  [competitive evaluation plan](competitive_evaluation.md).
- [ ] Complete controlled repeated comparison of the historical releases,
  current pure, actual maintained Rust and C control, across cold/steady,
  terminal/captured, manual, phase changes, composition and resources.
- [ ] Profile and improve confirmed regressions only; preserve correctness
  and observation guarantees. Re-run quiet comparisons and record accepted
  trade-offs. Update [performance.md](../performance.md) with release evidence.
- [ ] Collect real model trials and operator/agent comparisons, or explicitly
  defer unsupported claims. All reference-oracle checks are not model scores.
- [ ] Consolidate benchmark outputs and research controls after recording
  reproducible paths and adapting their test consumers. Keep important
  behavioral regression coverage and maintainers' native differential tests.

## 5. M15: candidate, documentation and release (P0)

- [ ] Finish API freeze, audit user-facing CHANGELOG, migration instructions,
  README, installed quickstart, docstrings, examples, typed signatures and
  architecture/native notes for consistency. Make default auto, explicit
  legacy, optional native build vs wheel install, dependency-free fallback,
  synchronous freshness limitations and actual lifecycle semantics clear.
  Keep simple examples first; show only measured advantages with methods and
  scope. Do not claim Rust speed from C results or agent superiority from
  reference-oracle checks. Add a capability/compatibility table for common
  tqdm patterns, limitations and migration path without promising complete
  tqdm API equivalence.
- [ ] Build Sphinx warnings-as-errors, resolve internal links and duplicate
  API listings; run executable README/quickstart/docs examples, test CLI help,
  examples/version from installed wheel offline. Verify API docs discover
  lazy names without accidentally making imports eager. Check wheel and sdist
  include required docs/types/source and exclude experiments/build debris.
- [ ] Audit dependency metadata, licenses, PyPI classifiers, min supported
  Python, default install dependency graph and public version policy. Remove
  truly unused generated artifacts only when all consumers are accounted for.
  Preserve `cp310-abi3` for conventional CPython, no runtime dependencies,
  deterministic build selection and explicit unsupported-host behavior.
- [ ] Set version `3.0.0rc1` only after approving scope. Build exact tagged
  candidate artifacts from a clean revision and its sdist, using approved
  native targets or explicit pure-only policy. Run full source/install CI,
  all supported interpreters, final artifact qualification, `ty`/`pyrefly`,
  `twine check`, wheel inspection, `uv lock --check`, and docs. Review actual
  CI results, not only local tests or earlier successful jobs. Archive hashes,
  provenance and evidence with the candidate. Exercise install/upgrade from
  2.x and fallback in clean representative environments. No publishing without
  maintainer approval; any TestPyPI upload is separately authorized.
- [ ] Freeze release notes and limitations, verify repository clean and
  Xcookie template output expected, dry-run signing/trusted publishing,
  distribution set and publication trigger. Ensure no duplicate version or
  unintended prerelease tag. Confirm version, artifacts, destination and
  approval; promote only the reviewed artifacts for that version. A new final
  version requires newly built/tested final-version artifacts rather than
  renaming rc wheels. No accidental release on ordinary branch push.
- [ ] After authorized publication, verify PyPI metadata, fresh pip/uv
  installs of each chosen platform/fallback, actual selected kernel, basic
  examples, docs and package version. Record recovery plan (fixed subsequent
  version or yank if appropriate; never replace already-published bytes).
  Open follow-up issues for deferred portability, safety or performance work.

## Sign-off rule

Green CI is necessary, not sufficient. The maintainer must approve known
limitations, performance/agent claims, native target set, version and the
publication action. A pure-only release may proceed if its correctness,
compatibility and packaging gates are satisfied and native publication is
explicitly deferred; it must not describe native wheels as already available.
Keep evidence and open items visible, and avoid starting another open-ended
feature campaign once these gates are met.
