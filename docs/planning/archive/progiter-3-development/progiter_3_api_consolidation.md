# M7c: API consolidation and lifecycle ergonomics

Status: implemented initial consolidation. This milestone supersedes the
canonical mapping recommendation in M7, not its ownership model.

## Design rules

- The core concepts are `ProgIter` (one task) and `ProgressManager` (coordinated
  presentation). Teach ordinary Python iteration and composition first.
- Keep execution configuration separate from mapping operations. Specialized
  execution adapters earn their place through distinct behavior, not aliases.
- Start and finish automatically where exhaustion is observable. Prefer
  explicit `update` / `close` for bounded manual work when cleanup on a body
  exception is not required. Use context management when deterministic early
  exit, exception recording, or resource ownership actually needs a scope.
- Preserve the public signatures and positional argument order of established
  interfaces. Document the iterable as the only positional task argument;
  `desc`, `total`, and other task options are keywords. Canonical factory:
  `pm(...)`; canonical manual methods: `update()`, `close()`, `reset()`.
  `pm.new`, `pm.progiter`, `step`, `end`, and existing compatibility names
  remain available. Manager `desc` and `total` defaults now merge correctly
  (None at the task factory means inherit those defaults).
- Minimize library-specific concepts needed to solve a task, not simply
  source lines. A model familiar with `map`, `zip`, `enumerate`, and
  `as_completed` should generalize from the basic iterator wrapper.

## Ordinary Python composition

```python
from progiter import ProgIter

results = list(ProgIter(map(abs, [-3, -1]), total=2))
```

`ProgIter` counts yielded items. For completed work, wrap a result iterator
rather than the input, or use manual updates after success. Supply the total
explicitly when a composed iterator has no reliable length. Historical core
length hints remain supported and are estimates, not proof of the total.
We do not introspect private map or zip state.

Fully consumed sync/async wrappers and nested managed tasks do not need a
manager scope. A bare iterator cannot deterministically detect a caller's
break or body exception. A retained partial iterator needs explicit close or
a scope. The enclosing caller remains responsible for its own resources.
Reaching a manual total is not an automatic finish: a total can be revised,
overshot, or followed by additional work. Auto-finish and additional file
conveniences are deferred; no speculative convenience aliases are added.

Implicit Rich display cycles now allocate a fresh presentation for the next
cycle rather than retaining all finished rows from previous cycles. Existing
rows remain visible within an active display. The plain backend excludes
silent tasks from coordination of visible lines. Independent overlapping
managers and arbitrary Rich stream routing remain outside this contract.

## Configured mapping

```python
from progiter.concurrent import ProgressMapper

mapper = ProgressMapper(executor='thread', max_workers=4, mode='log')
results = list(mapper.map(pow, [2, 3], [3, 2]))
assert results == [8, 9]
```

`map(function, iterable, /, *iterables)` and `map_unordered` accept only a
function and one or more sources. Configuration is on `ProgressMapper`;
optional `manager=pm` coordinates an existing display. Standalone mapper
calls select the explicit mode or environment, defaulting to `auto` (not
historical Rich auto-selection). The mapper imports no third-party package
by default. It creates a new executor per call, unless an existing executor
is supplied, in which case it borrows it. The configured object itself owns
no open worker pool between calls. Both mapper operations use the existing
bounded owner-side execution engine; no second measuring engine exists.

- Lazy result generator; input stops at the shortest source, with normal
  zip-style lookahead and bounded parallel prefetch. Only when all sources
  have `len()` is the minimum inferred; otherwise use an explicitly supplied
  total or unknown total. Manager task defaults can also supply the total.
- Ordered results and worker/source exceptions are delivered in input order.
  After observing a worker/source failure, stop submitting new jobs and
  deliver preceding outcomes before raising the failure. Infrastructure or
  owner-side failures can surface immediately. Unordered results have
  arbitrary tie order and fail immediately on observed errors.
- Count successful observed futures, not submissions or delivered outcomes.
  Thus progress can be ahead of the consumer, even on a failed run. Full
  exhaustion of a configured map completes the task, regardless of an
  inaccurate total. Closing a partial generator is not exhaustion.
- `max_pending` bounds pending futures plus buffered outcomes (not bytes).
  Polling occurs on the owner, not in a progress thread. It cannot observe
  progress during arbitrary blocking source or consumer code.
- Close a partially consumed generator to cancel queued work and join an
  owned pool. Running jobs cannot be forcibly stopped. Borrowed executors
  are never shut down. Owned process pools use spawn.
- This is not an exact implementation of every builtin map feature: no
  Python 3.14 strict option, speculative parallel execution is observable,
  and the result generator cannot be resumed after a propagated error.

Keep `ProgressManager.map` as a compatibility entry point for now. It accepts
its previous configuration arguments and one source, and retains immediate
observed failure delivery in ordered mode. It is no longer the recommended
mapping API. Both interfaces delegate to the same executor machinery. Do
not add `ProgIter.map`, `progress_map`, `thread_map`, or `process_map` aliases.

## Presentation selector

Prefer `mode` to the legacy combination of `backend` and `measure`. Mode
selection is explicit and discoverable on the manager constructor.

| Mode | Standalone | Manager |
| --- | --- | --- |
| auto | Stream-dependent plain terminal/log | Same |
| terminal | Existing terminal formatting | Plain |
| log | Sparse append-only records | Plain |
| jsonl | Structured records | Plain |
| legacy | Historical output | Plain |
| silent | Measure, no output or stream flush | Null measuring backend |
| rich | Not supported directly | Optional Rich |

`enabled=False` bypasses measurement, unlike silent mode. The global disable
still takes priority. `mode='silent'` on the plain engine also works for
individual managed tasks. A null or Rich manager has a fixed presentation
backend; it cannot switch backend per task. The legacy explicit selectors
remain supported, including `backend='none'` without measure (disabled),
`backend='none', measure=True` (silent), and `backend='progiter'` (plain).
Conflicting explicit backend/mode combinations are rejected. An explicit
legacy backend retains precedence over an incompatible environment mode.
The resolved `mode` value on Rich/null tasks now describes their actual
presentation, not the internal legacy formatting used to initialize them.

The historical default when mode and environment are omitted is unchanged
for existing constructors. Changing that default to `auto` requires release
migration and terminal polish. Rich is manager-only for now; do not set
`PROGITER_MODE=rich` globally for scripts that also use standalone ProgIter.
Full standalone Rich selection is deferred rather than introducing a second
construction path just for this renderer. No version bump or mandatory
runtime dependency is introduced.

## Usability evaluation

Corpus v4 adds held-out pairing and existing-futures composition tasks.
The latter requires successful-result counts and failure reporting, which
can be achieved by mapping `Future.result()` before wrapping the result
iterator; no progress context is needed for source-side errors. The corpus
has `name`, `basic`, and `guide` conditions. `basic` supplies just a short
iterator example and explains total and exhaustion. `check` now records
context statements/items and distinct syntactic ProgIter imports, alongside
candidate size and executable correctness. These are descriptive syntax
proxies, not a semantic judgment that a context or import was unnecessary.
Use hand-written reference solutions to verify the oracles; compare actual
models separately, with fixed prompts and conditions. Updated reference
solutions favor context-free use except where scope guarantees are required.

## Validation and release gates

- New targeted API tests cover normal map signatures, multiple sources,
  ordered worker/source errors, bounded consumption, process and borrowed
  thread pools, inaccurate totals, manager defaults, silent measurement,
  and implicit lifecycle across plain, Rich, and silent backends.
- Full suite with supplied xdoctest source: 367 passed, 7 skipped on
  CPython 3.13.5 (initial full run). Final fresh-extraction validation is
  recorded in the overlay delivery. All 13 reference solutions pass; see
  `progiter_3_api_usability_reference.json`.
- No new hot-loop work or mandatory dependency is required. No performance
  improvement is claimed; static type-checker, live model evaluation, and
  broader concurrency/compatibility validation remain release gates.
- M8 should improve the actual terminal presentation before deciding the
  3.0 default migration. Preserve the canonical API rather than accumulating
  convenience aliases.
