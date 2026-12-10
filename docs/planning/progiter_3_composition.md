# M7: Owner-driven composition, async sources, and executor integration

Status: initial implementation. The shared task engine, event schema, and
synchronous iterator hot path are retained. General concurrent mutation of a
manual task is not supported by this tranche.

## Ownership

A ProgIter is owned by its consuming thread or event loop. An async source
uses the same counting, rate estimation, lifecycle, and renderer hooks as a
synchronous source. Rendering and event callbacks are synchronous; no
background progress thread is created. Async context managers finalize the
progress scope, not the user's underlying source resources. Explicitly close
or exhaust a retained progress iterator before resetting the task.

An async task counts at yield. Observed asyncio.CancelledError is cancelled,
not failed. Cancellation and exceptions propagate. An error in the caller's
loop body is observable with an enclosing async task context, as for a
synchronous task context. Disabled async iteration returns the source's
async iterator directly. A configured source that was never entered is not
considered exhausted merely because the context ended normally.

## Executor map

`ProgressManager.map(fn, iterable, *, executor='thread', max_workers=None,
max_pending=32, ordered=True, poll_interval=1.0, **progress_kw)` returns a
lazy result iterator. It accepts an existing concurrent.futures.Executor or
owns a thread/process pool. Owned process pools use spawn rather than
inheriting a possibly multi-threaded process with an active renderer. Use
importable worker functions and a main guard; supply a borrowed executor for
other multiprocessing contexts. No progress task or callback is transmitted
to workers. The caller observes futures and updates one manual task.

The task counts successful observed results, including results buffered for
ordered delivery. It does not count submissions or failed futures. Count may
be ahead of delivered results. With an unknown source length, total remains
unknown; with a length or length hint, that value is used as the expected
count, unless explicitly overridden. Ordered delivery does not delay worker
exceptions once observed. In unordered mode tie order is not guaranteed.

The sum of pending futures and buffered completed results is bounded by
max_pending. This prevents a slow first item from producing unbounded ordered
buffering. It is an item bound, not a byte bound. Submission is lazy and
consumption-driven; a blocked source or caller can still delay observation.
On a wait timeout, the owner uses update(0) for a cooperative idle observation.
The renderer decides whether that merits an emitted record. Polling can be
turned off and is off when measuring is disabled.

Use contextlib.closing for a partially consumed result iterator. Queued owned
jobs are cancelled; owned pools wait for running jobs. Borrowed pools are
never shut down; pending jobs belonging to the adapter are cancelled where
possible, but running jobs may outlive the adapter. The task's terminal event
precedes waiting for pool cleanup and is not proof all jobs have stopped.
Application errors are preserved. Neither this nor a background heartbeat
can force an arbitrary running Python function to finish.

## Manager scopes and safe writes

Repeated nesting of the same manager retains its outer scope. Only the
outermost context exit closes remaining tasks. This is lexical nesting, not
a guarantee for overlapping contexts across independent threads or coroutines.
Separate nested Rich managers sharing a display share its console; arbitrary
per-task Rich stream routing is not solved here.

`pm.write(message)` is an owner-side operation on the manager's default stream.
It uses a fresh line for legacy output, sanitized text for log mode, a JSONL
info record for structured output, and the live console for Rich. Silent
managers suppress it. It does not intercept arbitrary print or logging calls,
nor coordinate unrelated writers. JSONL should use a dedicated stream.

## Validation

- 38 targeted composition contract tests, including real thread pools and
  spawned process pools, borrowed-pool cancellation, bounded source consumption,
  failures, async source ownership, actual asyncio task cancellation, nested
  scopes and renderer-aware writes.
- Full suite (Python 3.13.5, supplied xdoctest source): 308 passed, 7 skipped.
- Corpus v2 extends the seven previous reference cases with async receive and
  pool map; all nine reference solutions pass. This is not a model evaluation.
- Nine fresh-process import measurements per version, timing import after
  interpreter startup: M6 median 3.58 ms, M7 median 3.38 ms. These small samples
  do not establish a speedup. Neither version imports the actual thread or
  process pool implementation during package import. M7 imports the stdlib
  Executor type so public type annotations resolve at runtime.

To reproduce the import measurement, run nine independent processes from each
checkout with `python -c 'import time; t=time.perf_counter(); import progiter;
print((time.perf_counter()-t)*1000)'` and compare medians. No iteration speed
improvement is claimed for M7.

## Remaining work

Keep ownership explicit. Before adding opt-in synchronized manual updates,
choose a contract for multiple producers, snapshots, lifecycle, and renderer
serialization. Prefer owner-side aggregation (or an explicitly synchronized
manual mode) to locking the ordinary iterator. Test general threaded manual
updates, independent concurrent manager scopes, and logging integration with
real consumers. Also investigate file/stream wrappers, high-fan-out output
coalescing, and terminal improvements in later milestones. Static type-checker
and live-model validation are still outstanding. No new mandatory dependencies
or version change.
