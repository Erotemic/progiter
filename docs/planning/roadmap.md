# ProgIter 3 release roadmap

Status snapshot: 2026-12-10 (US Eastern time). This is the active plan, not
an assertion that every proposed capability has shipped. Update the evidence
and checklists as each milestone closes. Do not declare the release ready
solely because an implementation patch exists.

## Mission and constraints

Make ProgIter a leading general-purpose progress iterator for people and
coding agents. Optimize useful information per unit of work, not only the
cheapest tight-loop benchmark. Ordinary Python composition should remain the
natural API. Report progress honestly, support captured output by default,
keep synchronous iteration free of mandatory background threads, preserve a
compiler-free installation with zero mandatory runtime dependencies, and make
all native release binaries use the CPython 3.10 stable ABI (`cp310-abi3`).
Rust (`no_std`) is the maintained acceleration target; C is an independent
developer reference, not a distribution target. Preserve pure Python as a
first-class implementation, including PyPy and unsupported native platforms.
Do not add features or aliases merely to match a competitor's feature list.

## Where we are

The M0--M10e implementation campaign established the shared measurement
engine, lifecycle, log/terminal/JSONL renderers, snapshots, adaptive sampling,
async and executor integration, typing, lazy optional kernels and PEP 517
packaging. M11 consolidated the repository; M12 switched omitted presentation
selectors to stream-aware `auto` with deliberate legacy selectors preserved.
M13 extended Rust qualification and added opt-in Xcookie wheel routing.

The last fully green pre-migration baseline is `0a3305203037e32a3a98c836f3f9aae8320787e3`.
The current observed PR #41 head is
[`3739c814b6499bebc3f51aecaaa7bd6a46f5e06b`](https://github.com/Erotemic/progiter/pull/41).
At this head, [SourceChecks](https://github.com/Erotemic/progiter/actions/runs/48694249988)
passed **13/13**, including all new Rust platform jobs. Ordinary
[PurePyCI](https://github.com/Erotemic/progiter/actions/runs/48694250009)
passed 23/32 jobs; the nine failed Windows CPython jobs all report the same
missing-build-tool regression test failure. Do not call this revision green.
The development version is still 2.1.0. Native release routing is disabled.
The M14 evaluation overlay is committed locally in `0bbff75`; the
comprehensive release plan is committed in `65bcaad`. Neither was part of
the previously observed pushed revision. The user-provided toothbrush screening table was
collected under load and lacks its full raw report in the review context.

| Milestone | State | Remaining closure work |
| --- | --- | --- |
| M0--M10e: shared engine and acceleration | Implemented, historical green baseline | Preserve contracts; final release verification |
| M11: consolidation | Implemented | Final dead-code/tool retirement after comparisons |
| M12: defaults and API freeze | Implemented; Windows test failure outstanding | Fix the platform fixture, static/downstream compatibility, migration review |
| M13: native distribution | 13/13 qualification jobs green at observed head | Archive/audit actual artifacts, safety, portability, licenses, publication rehearsal |
| M14: release evaluation | Initial harness and screening results | Broader competitor matrix, controlled reruns, Rust measurement, targeted optimization, actual agent trials |
| M15: release candidate | Pending | Version, documentation, distribution rehearsal, release evidence review |
| 3.0.0 | Not released | Explicit maintainer publication approval |

## Execution order and gates

Use [release readiness](release_readiness.md) as the closure ledger and
[competitive evaluation](competitive_evaluation.md) as the M14 implementation
and measurement contract. These supersede historical proposed work while
preserving the evidence in [the development archive](archive/progiter-3-development/README.md).

1. **M12-close (P0):** repair the Windows test fixture without widening the
   supported native-host contract. Get a clean source and installed-artifact
   matrix; review default migration, type consumers and old usage patterns.
2. **M13-close (parallel with M14, P0 for native publication):** preserve the
   successful qualification evidence, complete safety and platform-floor
   audits, and test Xcookie's release routing without publishing. Select only
   qualified targets. Never publish C reference or raw host Linux wheels.
3. **M14a (P0 for performance claims):** extend the actual release harness,
   including Progressbar2 pure and `[fast]`, reproduce upstream measurements,
   then collect quiet-machine results on pinned artifacts. Establish default
   versus service-matched comparisons before diagnosing performance.
4. **M14b (P1, conditional):** profile and improve confirmed bottlenecks in
   Python startup/hot loop and Rust integration. Freeze each change behind
   behavior tests and repeat the matched benchmark. Do not weaken the clock
   probe bound, lifecycle or output semantics just to improve a number.
5. **M14c (P1):** compare real-world output, ETA, resource use and agent usage.
   Validate oracles, run actual models, and distinguish conformance from
   adoption. Publish only supported claims; identify deferred experiments.
6. **M15 (P0):** final cleanup and migration, full docs/typing/compatibility
   review, RC artifacts, installation and publishing rehearsal, and explicit
   sign-off. Requalify the exact release artifacts after any build-affecting
   change. Native publication is conditional; pure-only remains a deliberate
   fallback, not a reason to relax native acceptance criteria.

## Working references

- [Architecture](../architecture.md), [migration](../migration.md),
  [performance evidence](../performance.md), [native distribution](../native_distribution.md).
- `progiter/quickstart.rst` is the installed usage guide and
  `dev/benchmarks/README.md` indexes developer tools. If the M14 overlay is
  installed, `docs/evaluation.md` describes the current runnable harness.
- [Release readiness](release_readiness.md) records blockers, ownership and
  acceptance evidence; [competitive evaluation](competitive_evaluation.md)
  specifies the expanded evaluation, including results not yet available.

## Deferred unless evidence changes priorities

Notebook widgets, a standalone Rich construction path, background refresh
threads in the default engine, extra aliases, additional native languages,
free-threaded native binaries, speculative optimizations, and a major build
backend rewrite. Investigations that compare a competing implementation's
fast path may inform ProgIter, but must not import that package's dependency
or threading policy into the runtime by default. Stop optimizing when further
improvements do not justify the maintenance and correctness cost.
