# ProgIter 3 release roadmap

## Current state

The M0--M10e campaign is implemented, with a green baseline at
`0a3305203037e32a3a98c836f3f9aae8320787e3` (PR #41). Both
[PurePyCI](https://github.com/Erotemic/progiter/actions/runs/48684792597) and
[SourceChecks](https://github.com/Erotemic/progiter/actions/runs/48684792643)
passed on that revision. The ordinary matrix covered CPython 3.10--3.15 and
PyPy 3.11 on Linux/macOS/Windows. Native qualification covered the same
`cp310-abi3` wheel on CPython 3.10--3.14 for C on all three platforms and Rust
on Linux. This is not evidence for untested native platforms or interpreters.
The development version is still 2.1.0; no release has been published.

The maintained description is [architecture.md](../architecture.md), the
installed public guide is `progiter/quickstart.rst`, and the measured baseline
is [performance.md](../performance.md). Historical decisions and benchmark
reports are in the [development archive](archive/progiter-3-development/README.md).

## Remaining milestones

### M11: Consolidation

- Preserve the known-green source, API, defaults, and native algorithms.
- Archive historical documents and obsolete standalone benchmark entry points.
- Maintain one dependency declaration in pyproject.toml; keep uv.lock and its
  generated strict CI exports. Keep the native source-distribution inputs.
- Keep regression tests and executable research controls until M14 evidence
  has been captured. Do not treat historical PyO3 as a supported backend.
- Consolidate the changelog, maintainer documentation, and benchmark entry
  points. Validate source and artifact builds after the moves.

### M12: Public API and default-policy freeze

Decide and test the proposed 3.0 default change to stream-aware `auto`, with
append-only log output on non-TTY streams and a width-aware terminal on TTYs.
Resolve the compatibility of explicit legacy formatting options, explicit
backend/auto_policy arguments, environment precedence, and Rich opt-in before
changing defaults. Keep stdout, aliases, context-free iteration, and documented
cleanup guarantees unless a separately justified migration is agreed. Audit
public typing (including generic/async use) and downstream subclass behavior.
Provide a migration guide for every intentional incompatibility. Do not bump
versions or change the default native alias as a side effect of M11.

### M13: Native distribution

- Keep Rust as the preferred maintained binary and C as an independent
  reference. Re-qualify the actual Rust distribution on all intended targets.
- Extend the same-wheel checks to CPython 3.15; qualify Linux ARM64 and portable
  Linux tags, then macOS and Windows Rust. Establish sanitizer and
  subinterpreter evidence; retain the pure fallback on free-threaded and
  non-CPython interpreters. Audit panic and ownership paths and distribution
  notices, including the Rust toolchain/core obligations.
- Add optional-native release support in Xcookie, preserving the universal
  wheel and sdist. Test real installer selection and audit the final repaired
  artifacts. No version-specific binaries as a substitute for the stable ABI.
- Choose supported native release targets deliberately. A pure-only 3.0 is a
  viable fallback if native publication is not ready; no unqualified wheels
  may be published. The current purepy release policy remains until changed.

### M14: Release-candidate evaluation

Use the benchmark entry points described in [performance.md](../performance.md). Compare the final candidate against
ProgIter 2.0 and the pre-overhaul tree, Python and Rust/C implementations,
tqdm, and Rich with equivalent work and reported refresh policy. Record
import/first-use costs, per-item overhead, memory, output budgets, and
responsiveness. Record exact revisions and environment, paired distributions,
and known limitations. Run a small controlled model evaluation using the
existing held-out task corpus; reference solution success is not model success.
Archive retired research variants only after preserving reproduction paths.

### M15: Release candidate and publication gate

Consolidate the migration guide and user-facing documentation, run all
executable examples and a warnings-as-errors Sphinx build, verify Xcookie
regeneration is semantically idempotent, check dependency/license metadata,
build the intended `3.0.0rc1` artifacts and test them out of tree. Confirm
all supported platform checks and review the changelog. Publication is a
separate maintainer decision.

## Deferred

Additional convenience aliases, a standalone Rich construction path, notebook
widgets, background refresh threads, and speculative hot-loop optimization are
outside the release plan. Avoid feature expansion without a demonstrated need.
