ProgIter quick reference
========================

Progress for Python loops, async sources, manual work, and multiple tasks. No mandatory
runtime dependencies. The plain engine is synchronous. Install with
``pip install progiter``. For full signatures use ``help(ProgIter)`` and
``help(ProgressManager.progiter)``.

Iterate
-------

.. code:: python

    from progiter import ProgIter

    results = [x * x for x in ProgIter(range(5), desc='Compute', mode='log')]
    assert results == [0, 1, 4, 9, 16]

The wrapper counts items yielded, not successful processing. It infers total
from len() or a length hint when available. Pass total= explicitly if known.
For a generator without a length hint, the total stays unknown unless set:

.. code:: python

    from progiter import ProgIter

    prog = ProgIter((x for x in range(4)), desc='Receive', mode='log')
    assert list(prog) == [0, 1, 2, 3]
    assert prog.n == 4 and prog.status == 'completed'

Manual work and confirmed completion
------------------------------------

.. code:: python

    from progiter import ProgIter

    with ProgIter(total=12, desc='Download', mode='log') as prog:
        for chunk in (b'abc', b'defgh', b'ijkl'):
            # Write the chunk successfully, then report its length.
            prog.update(len(chunk))
    assert prog.n == 12 and prog.status == 'completed'

update(n=1) adds n, not an absolute count; it starts lazily. step(inc=1)
is equivalent. update(0) observes without advancing. Do not also call
update() once per item in an iterable wrapper unless you intend to add counts.
Use manual mode for completed work, bytes, batches, or work reported by other
code. An unknown manual total is permitted. Assign prog.total when it becomes
known. initial= sets the starting count.

Early exit and failure
----------------------

.. code:: python

    from progiter import ProgIter

    with ProgIter(range(10), mode='log') as prog:
        for item in prog:
            if item == 2:
                break
    assert prog.n == 3 and prog.status == 'closed'

.. code:: python

    from progiter import ProgIter

    try:
        with ProgIter(total=2, mode='log') as prog:
            prog.update()
            raise ValueError('processing failed')
    except ValueError:
        assert prog.n == 1 and prog.status == 'failed'

Use with when the caller may break, raise, or be interrupted. A bare iterator
cannot see exceptions in the caller's loop body; close() or a context ensures
finalization. Observed KeyboardInterrupt and asyncio.CancelledError are cancelled; other
observed errors are failed. A bare break on a retained iterator does not close it automatically.
The source's resources are still the caller's responsibility.

Status values: created, running, completed, closed, cancelled, failed.
Exhaustion completes iterable work even if the declared total was inaccurate.
Normal manual close completes when total is unknown or n >= total, otherwise
closes. Reaching total alone does not finalize. close() is idempotent; reset()
starts a new lifecycle at the initial count, but does not rewind the source.
Exhaust or close any retained consuming iterator before reset().

Extra information and reuse
---------------------------

.. code:: python

    from progiter import ProgIter

    with ProgIter(total=2, mode='log') as prog:
        prog.update()
        prog.set_postfix(errors=0, cached=1, refresh=False)
        prog.update()
    prog.reset(total=1)
    prog.update()
    prog.close()
    assert prog.n == 1 and prog.status == 'completed'

set_description(desc, refresh=False) changes the label.
set_postfix(text_or_mapping, refresh=False, **metrics) adds display details.
set_extra(text_or_callable) is the original extra-message interface.
Use refresh=False inside loops; explicit refresh() bypasses log throttling.
For occasional plain-terminal prints call ensure_newline() first. Rich live
output has separate ownership rules. ProgIter.write() is a simple stream write,
not a synchronized tqdm logging facility.

Multiple tasks
--------------

.. code:: python

    from progiter import ProgressManager

    with ProgressManager(mode='log') as pm:
        for group in pm.progiter(range(2), desc='Groups'):
            for item in pm.progiter(range(3), desc=f'Group {group}'):
                pass

pm.progiter(iterable=None, total=None, desc=None, **options) returns a managed
ProgIter; pm(...) and pm.new(...) are aliases. Manager options become task
defaults. Specify backend='progiter' to force plain synchronous presentation,
backend='rich' for optional Rich live output, or backend='none' to disable.
Without a mode override, backend='auto' can choose Rich if installed.
Do not pass mode to an explicit rich or none manager. Managers finalize active
tasks on context exit. They do not provide synchronized cross-thread updates.

Silent measurement versus disabling
------------------------------------

.. code:: python

    from progiter import ProgIter, ProgressManager

    with ProgressManager(backend='none', measure=True) as pm:
        prog = pm.progiter(range(3))
        assert list(prog) == [0, 1, 2]
    assert prog.n == 3 and prog.status == 'completed'

    disabled = ProgIter(range(3), enabled=False)
    assert list(disabled) == [0, 1, 2]
    assert disabled.n == 0 and disabled.status == 'created'

Disable is a pass-through: no counts, lifecycle, or output. Silent measurement
retains counts and status without displaying. Global PROGITER_DISABLE overrides
both.

Output and environment
----------------------

Use mode='log' for captured logs, CI, and coding agents, including under a PTY.
mode='auto' selects terminal on interactive streams (unless TERM=dumb), log
otherwise. mode='terminal' uses existing terminal formatting; mode='legacy'
is the historical default. mode='jsonl' emits versioned JSON objects, one per
line, with the same sparse policy as log. The default destination is stdout; use stream=
(or file=) to select another text stream. Use stderr when stdout carries data.

.. code:: python

    import sys
    from progiter import ProgIter

    for item in ProgIter(range(3), mode='log', stream=sys.stderr):
        print(item)

Set environment policy before constructing tasks, for example:

.. code:: bash

    PROGITER_MODE=log PROGITER_MIN_INTERVAL=10 PROGITER_MAX_INTERVAL=60 python my_script.py
    PROGITER_MODE=jsonl python my_script.py
    PROGITER_DISABLE=1 python my_script.py
    PROGITER_MAX_PROBE_ITEMS=4 python my_script.py

Explicit task settings override manager defaults, then environment, then
library defaults. PROGITER_DISABLE=1 overrides all enabling. Explicit Rich
and none backends retain their own presentation. Log intervals are seconds:
min_interval=10 by default, max_interval=max(60, min_interval) by default.
Explicit refresh bypasses the minimum. Automatic records are sparse and include
start and observed outcomes. The max interval is a desired gap at observation
opportunities, not a deadline. A synchronous iterator cannot report while
blocked inside user code or guarantee a wall-clock heartbeat. "No count change"
means only no change between observations, not proof of a stuck process.

Structured observations and events
----------------------------------

Every measuring task has snapshot(), including Rich and silent tasks.
Snapshots are immutable; to_dict() returns a detached JSON-compatible dict.

.. code:: python

    from progiter import ProgIter

    with ProgIter(total=12, unit='byte', mode='log') as prog:
        prog.update(12)
    stats = prog.snapshot()
    assert stats.completed == 12 and stats.status == 'completed'
    assert stats.unit == 'byte'

snapshot() reads the clock while running, but does not render, change the
scheduler, or recompute the sampled rate. snapshot(fresh=False) does not read
the clock. completed is current; sampled_count and sample_elapsed identify the
last count-changing sample (or start). elapsed, sample_elapsed, eta, rate and
seconds_since_progress use seconds or count units per second; missing values
are None. seconds_since_progress is time since the last sampled count change
when the current count agrees with the sample, not proof of a stall. If the
count differs, it is None. Terminal timing is frozen. A disabled task has no
timing samples and does not count iterated items. The initial offset is
included in completed. The rate uses the existing estimator and does not
include any chunksize scaling.

For machine consumers, use a dedicated text stream and mode='jsonl'.

.. code:: python

    import io
    import json
    from progiter import ProgIter

    stream = io.StringIO()
    with ProgIter(total=2, mode='jsonl', stream=stream, task_id='index') as prog:
        prog.update(2)
    records = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert records[0]['event'] == 'start'
    assert records[-1]['event'] == 'terminal'
    assert records[-1]['status'] == 'completed'
    assert records[-1]['schema_version'] == 1

For direct integration, pass a callable event_sink. The sink receives a
ProgressEvent, whose snapshot is the same public observation and whose
to_dict() and to_json() methods serialize the event. This works without text
output using a silent measuring manager:

.. code:: python

    from progiter import ProgressManager

    events = []
    with ProgressManager(backend='none', measure=True, event_sink=events.append) as pm:
        with pm(total=1, task_id='parent') as parent:
            for item in pm(range(2), parent=parent, unit='image', metadata={'group': 1}):
                pass
            parent.update()
    assert events[-1].event == 'terminal'
    assert events[-1].snapshot.status == 'completed'

Task IDs are stable for the object's lifetime; run IDs change on reset.
The optional parent=task links to the parent's current run at construction.
Sequences start at 1 for each run. Events are start, progress and terminal;
closing a never-started measured task emits only a terminal event. A manager's
update_info() emits a separate info record in JSONL mode (not a lifecycle
callback). Unknown/nonfinite estimates serialize as null. Metadata accepts
string keys and JSON scalar values only. Static postfix text is included;
dynamic extra callbacks are not evaluated by snapshots or JSONL.

Event sinks are synchronous and run only at emission opportunities, not per
item. JSONL and log callbacks follow the sparse policy; other backends follow
their display schedule. Sink and JSONL stream errors propagate, except that
cleanup preserves an original application error. Do not reenter tasks from
sinks. Do not mix ordinary print/log output or different renderer modes on
a JSONL stream; the library cannot coordinate unrelated writes. There are no
general thread-safety or wall-clock heartbeat guarantees in this API.

Async sources and concurrent work
---------------------------------

Use async for with an async source. The same engine counts yielded items,
reports outcomes and supports every measuring backend. async with records
body exceptions and cancellation, even when the caller retains the iterator.

.. code:: python

    import asyncio
    from progiter import ProgIter

    async def source():
        for item in range(3):
            await asyncio.sleep(0)
            yield item

    async def main():
        async with ProgIter(source(), desc='Receive', mode='log') as prog:
            items = [item async for item in prog]
        assert items == [0, 1, 2]
        assert prog.n == 3 and prog.status == 'completed'

    asyncio.run(main())

The async adapter does not close the underlying async source for you. Use
contextlib.aclosing for a caller-owned async generator with resources, and
close or exhaust any retained progress iterator before reset(). An async
context finalizes the progress task, not arbitrary resources. Output and
callbacks are synchronous on the consuming event-loop thread; they must
not block it for long. There is no concurrent access to a single task.

For independent work, use ProgressManager.map() instead of updating a
shared progress object from worker threads or processes.

.. code:: python

    from progiter import ProgressManager

    with ProgressManager(mode='log') as pm:
        values = list(pm.map(abs, [-3, -1, 2], max_workers=2, desc='Compute'))
        pm.write('Results collected')
    assert values == [3, 1, 2]

map() is lazy and returns an iterator. It counts successful observed future
results, which can be ahead of the results delivered to the caller. Results
are returned in input order unless ordered=False (observed completion order,
with arbitrary tie order). A worker or source failure propagates when observed,
even in ordered mode. max_pending=32 by default bounds submitted but unconsumed
work, including buffered results; set it independently of max_workers. It
accepts executor='thread' (default), executor='process', or a caller-owned
concurrent.futures.Executor. Process workers require picklable functions and
arguments. Owned process pools use spawn; put the call under the usual
if __name__ == '__main__' guard in scripts and use importable worker functions.
For a custom process start context or pool lifetime, supply an existing pool.

On early termination, explicitly close the map iterator to cancel queued
work and shut down an owned pool. Running jobs cannot be forcibly cancelled;
owned pools wait for them. Borrowed pools are never shut down and their
running jobs may outlive the iterator.

.. code:: python

    from contextlib import closing
    from progiter import ProgressManager

    with ProgressManager(mode='log') as pm:
        with closing(pm.map(abs, range(100), max_pending=4)) as results:
            assert next(results) == 0

While waiting for workers, map() polls every poll_interval=1.0 seconds by
default (None disables polling). This lets the owner report idle observations
without a background progress thread; it does not force an emitted record,
interrupt a blocked source iterator, or run while the consumer processes a
result. Disabled progress still runs the work but does not poll for progress.

Call pm.write(message) on the progress owner for an informational message
on the manager's default stream: legacy text on a fresh line, sanitized log
text, JSONL info, or Rich console output. Silent/disabled managers suppress
it. Do not mix arbitrary print/log records into a structured stream. It is
not a global logging interceptor. Nested contexts of the same manager keep
the outer scope active; only the outermost exit closes its remaining tasks.
Keep manager lifetimes in one thread or non-overlapping async scopes. Separate
Rich managers sharing a live display still share its console.

Common options and methods
--------------------------

* desc: label; total: expected count, inferred when omitted; initial: offset.
* enabled=True; disable=True is a compatibility alias for disabling.
* time_thresh=2.0: desired sampling/display interval in seconds.
  Default homogeneous='auto' adapts throughout the run. max_probe_items
  (environment PROGITER_MAX_PROBE_ITEMS, default 16) bounds yielded items
  between clock probes, not elapsed seconds. Set it to 1 for a clock check
  after every item, or choose a larger gap for cheap, predictable loops.
  homogeneous=True allows unbounded adaptive gaps; homogeneous=False
  measures rate every item; adjust=False uses a fixed freq. None of these
  options can observe work while user code is blocked.
* eta_window=64: rolling rate over at most 64 measurements (not items);
  eta_window=None uses cumulative throughput.
* verbose=0 disables; 1 redraws; 2 uses new lines; 3 fixes frequency.
  Prefer mode='log' for sparse logs, not verbose=3.
* show_percent, show_rate, show_eta, show_total: display controls (default True).
* n: current count; status: observed lifecycle; total: declared/inferred total.
* begin() starts explicitly and returns self; update(n) and close() return None.
* reset(total=None) retains total when omitted and resets measurement history.
* file and disable are common tqdm keyword aliases; miniters/mininterval map to
  sampling controls (not the log emission interval). position, dynamic_ncols,
  leave, smoothing, and lock/clear/unpause compatibility methods do not provide
  their tqdm behavior. Not a full drop-in replacement.

Type hints preserve iterable item types: ProgIter[T] and manager-created tasks
iterate over T (synchronous or asynchronous sources). Use a plain ProgIter
when you only need one task. General synchronized manual updates and a
background heartbeat are not implemented in this version.
