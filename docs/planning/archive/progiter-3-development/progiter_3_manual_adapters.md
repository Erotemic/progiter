# M7 follow-through: manual producer reporting, stream transfers, compact logs

Status: implemented. This is an opt-in extension of the shared engine, not a
second iterator, renderer, or scheduling policy. No default output changes.

## Threaded producer reporting

Use `pm.map()` for independent futures. For existing worker code that can
report partial work, use `with prog.collect_updates() as updates:` inside a
manual ProgIter task context. Workers call `updates.update(n)` for successfully
processed units; the owner periodically calls `updates.drain()` and joins
workers before closing the counter. The counter is safe for multiple producers
within one process. Each increment is a nonnegative integer (booleans are
rejected). There is no queue of updates: only a pending integer and a lock.

Drain atomically detaches the pending count, releases the lock, and updates the
existing manual task. Increments arriving during delivery belong to the next
batch. A zero-count drain still gives the scheduler an observation opportunity.
The counter context begins the task if necessary, and on exit seals and drains
the pending count once, even on application failure. It does not finish the
ProgIter; the outer task context owns lifecycle and error classification.
Closing a counter is idempotent on the owner. Late producer updates raise.
A sink/delivery failure seals the counter and abandons undelivered batches;
a possibly applied batch is never retried automatically. Cleanup preserves
an original application exception. Disabled tasks accept increments without
measuring them.

The underlying task and renderer remain single-owner. Only the counter's
update method is designed for concurrent calls. Snapshots reflect counts
already drained, not pending worker reports. No rendering, timer calls or
callbacks occur in the producer critical section. No new thread is started.
The owner determines when observations happen; if it blocks without draining,
reports remain pending. Callbacks must not reenter the progress engine or
counter's owner-side methods. This does not establish support for arbitrary
shared task mutation, overlapping manager scopes, or cross-process counters.

Both manual adapters are bound to the task's current run and creating thread.
They reject an iterable task, a finished task, use after reset, and owner-side
operations from a different thread. Do not finish/reset a task while its
adapters are in use. Normal iterator and manual update paths do not acquire
any additional locks.

## Borrowed stream transfers

`prog.wrap_stream(raw)` returns a typed `ProgressStream` adapter. It delegates
counted read/write methods and line iteration to a caller-owned file. The
manual task starts before the first counted I/O call. Successful returned
reads count their length, readinto/write count the integer returned by the
underlying call, readlines counts the sum of the returned lengths, and EOF
or None is a zero-count observation. Return values are preserved. Binary
streams count bytes and text streams count characters, not encoded bytes;
choose `unit` and `total` explicitly. A failed call is not counted, even if it
has partial side effects. Accepted writes do not prove persistence to disk.
Counts measure transfers, not position; rereading counts again. The wrapper
is deliberately not a transparent IOBase replacement and does not intercept
writelines, arbitrary file methods, or operations performed through `raw`.
Only the documented methods are counted; use raw for unmetered operations,
and retain ownership of flushing and closing. Keep the progress task in a
context for deterministic failure and terminal outcome reporting.

## Compact text log policy

`log_compact=True` is intentionally conservative. For text log mode only,
the initial start record is not written; normal policy and event sequence
advance as if it had been written. The next eligible progress observation is
rendered normally, and every started task's terminal outcome is retained.
The first idle text observation says 'no count change since start' rather
than claiming a previous visible report. Explicit refresh after start can
force a record. Reset clears the presentation state for the new run. This
setting does not alter JSONL or event sinks, and is ignored by other modes.
The default remains False. Use on short child tasks, not tasks where the
consumer needs an immediate start announcement. This is lifecycle-record
compaction, not aggregation across different child tasks.

Run `python dev/benchmarks/bench_output_budget.py --compact` for a deterministic
comparison. The fanout workload uses 100 ten-item children and a normal
parent task, each child taking 0.1 simulated seconds. Only the children opt
into compact mode. Results (UTF-8 bytes, not tokens):

| Mode | Records | Bytes |
| --- | ---: | ---: |
| log | 202 | 9,976 |
| compact log | 102 | 5,986 |

This removes 100 redundant initial lines (49.5% of records, 40.0% of bytes)
while retaining every child's terminal line and both parent records. The
remaining single terminal per child is intentional; cross-task summaries can
be investigated later if workloads justify them, without hiding failures.
Complete results are in `progiter_3_compact_output_budgets.json`.

## Validation

- Full suite with Python 3.13.5 and the supplied xdoctest source: 341 passed,
  7 skipped. Includes real thread pools across all measuring backends, owner
  checks, increments during callback delivery, cleanup and stale-run checks,
  temporary files, partial/nonblocking I/O, failure propagation, and compact
  lifecycle/event assertions.
- Existing documentation examples and two new executable guide examples pass.
- Corpus v3 adds threaded-increments and stream-transfer; all eleven reference
  solutions pass. This checks the fixture, not live LLM performance.
- No new mandatory dependencies, package version change, or default output
  change. No claim about iteration speed; the ordinary iterator loop is
  unchanged. A new static consumer fixture is included; mypy and pyright
  were unavailable in this environment.

Remaining composition limitations: no arbitrary concurrent manager mutation,
no background heartbeat, no automatic interception of arbitrary logging, no
transparent file proxy, and no cross-task aggregate summaries. Move on to M8
with these constraints explicit, prioritizing terminal width/Unicode safety
and unit formatting over more advanced features.
