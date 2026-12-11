# ProgIter architecture and maintenance contract

This describes the implemented 3.0 development tree after the M12
default-mode migration and M13 qualification tooling. The public usage reference is
[`progiter/quickstart.rst`](../progiter/quickstart.rst), which is both shipped in
the wheel and included by the Sphinx quickstart page. `help(ProgIter)` and the
actual signatures are authoritative. See the [release roadmap](planning/roadmap.md)
for outstanding decisions rather than inferring them from historical proposals.

## Source map

| Module | Responsibility |
| --- | --- |
| `progiter/progiter.py` | Public task, iterator/manual/async lifecycle, sampling, accounting, legacy presentation, integration with optional native state. |
| `progiter/_kernel.py` | Python hot-state layout, private ABI, eligibility and lazy native loading. |
| `progiter/_events.py` | Immutable public snapshots/events and strict versioned JSON records. |
| `progiter/_log.py` | Output-mode and environment policy, sparse append-only log rendering. |
| `progiter/_terminal.py` | Width-aware terminal rendering; no separate accounting. |
| `progiter/manager.py` | Task coordination, plain/Rich/null presentation, display ownership. Imported lazily. |
| `progiter/concurrent.py`, `_executor.py` | Configured parallel mapping and bounded owner-side execution. |
| `progiter/_manual.py` | Thread-safe pending updates and borrowed stream metering. |
| `native/rust/src/raw.rs` | Maintained raw stable-ABI Rust implementation, shared by Rust research crates. |
| `progiter/_native_src/kernel.c` | Independent C implementation of the same private kernel contract. |
| `native/` | PEP 517 adapter, native build, FFI integrity checks, artifact provenance and safety policy. |

One task owns the count, lifecycle, rate samples, and refresh policy. Managers
and renderers consume engine observations, rather than maintaining a second
estimator or inferring completion from displayed percentages. Presentation
still includes legacy code inside the task class; this is not a claim that
all renderers are separately pluggable. Do not duplicate measurement logic.

## Lifecycle and ownership invariants

- Iterable progress counts items yielded, not successful processing by the
  caller. Manual updates represent explicitly reported work. Configured mapping
  counts successful observed futures, which can precede consumer delivery.
- Exhaustion is observable; a bare break or a caller exception is not
  necessarily observable by a retained iterator. Use a task context or close
  the retained iterator for deterministic cleanup. Manual completion depends on
  explicit close and the current total; reaching a total alone is not completion.
- States are `created`, `running`, `completed`, `closed`, `cancelled`, and
  `failed`. Never equate closed/failed/cancelled with success. Reset begins a
  new run and does not rewind the source. Preserve the original exception if
  progress cleanup fails.
- Default automatic sampling bounds the gap between clock probes in items
  (16 by default); it is not a wall-clock heartbeat. Explicit homogeneous and
  fixed-frequency modes make different tradeoffs. Zero-count observations
  should not overwrite the last count-changing sample.
- Snapshot reads are not refreshes. Unknown estimates remain unknown; JSONL
  uses schema version 1 and per-run sequence numbers. Disabled progress is
  non-measuring; silent progress measures without presentation.
- Only the owner changes task state and renders. Borrowed pools and streams
  stay caller-owned. Thread update producers enqueue increments and the owner
  drains them. Do not add background threads to ordinary iteration.

## Presentation and compatibility

Stream-aware auto is the default, and the default destination is stdout. Explicit `mode='auto'` chooses terminal or log based on the stream;
`mode='legacy'`, `terminal`, `log`, `jsonl`, and `silent` are supported.
Rich is a manager presentation option. The historical manager auto policy
and legacy aliases still exist; do not confuse it with explicit `mode='auto'`.
For new examples, favor `ProgIter(iterable, ...)`, `pm(...)`, `update()` /
`close()`, and standard Python iterator composition. Use `ProgressMapper`
when bounded parallel execution is needed. Preserve compatibility aliases and
positional signatures; document rather than guess at unsupported tqdm features.

## Native boundary

The kernel increments live state before yielding and checks its deadline on
resume. Lifecycle, exceptions, scheduling and display remain in Python. Native
acceleration is private and optional. The cold threshold is 16,384 known
remaining items; once loaded, a known length of at least 4,096 (or unknown
length) can use it. Eligibility depends on the interpreter and the exact
engine fast-path contract. `PROGITER_DISABLE_NATIVE=1` forces the fallback.

All binaries target conventional CPython's 3.10 stable ABI (`cp310-abi3`),
not free-threaded Python or PyPy. The Rust core uses maintained, pinned FFI
bindings, not high-level PyO3 or the Rust standard library. Read
[`native/README.md`](../native/README.md) before changing raw references, GC,
reentrancy, panic handling, or allocation. Rust does not make an unsafe FFI
boundary inherently memory safe. No ordinary Python error may trigger a
Rust panic. Keep C independent so differential tests remain useful.

## Build and CI ownership

- `pyproject.toml`: PEP 621 metadata/extras and the PEP 517 backend selection.
  The setuptools adapter has an explicit private-hook version bound; avoid
  increasing it without build qualification. The sdist carries maintained
  native build inputs listed in `MANIFEST.in`.
- `uv.lock` is authoritative for strict installs. `requirements/locks/*.txt`
  are generated exports, not independent dependency declarations. Do not
  reintroduce requirements source files or setup.py. The legacy empty
  requirements package-data pattern emitted by Xcookie is inert; removal
  belongs in the upstream template rather than a local recurring edit.
- Xcookie owns the workflow templates. Keep project-specific qualification
  commands in `tool.xcookie.ci_source_checks` and `dev/ci/qualify_native.py`.
  Do not hand-edit generated workflows. The current release workflow publishes
  the universal pure wheel and sdist, not native qualification artifacts.
  Optional wheel publication is a separate explicit configuration decision; see
  [native distribution](native_distribution.md).
- Build the same native wheel once, inspect tags/content and independently
  audit the ABI, then exercise the identical bytes across target interpreters.
  See the native README for current platform limitations.

For development commands and testing start with [AGENTS.md](../AGENTS.md).
The [performance report](performance.md) describes benchmark provenance.
