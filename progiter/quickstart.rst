ProgIter quick reference
========================

Progress for Python loops, async sources, manual work, and multiple tasks. No mandatory
runtime dependencies. The plain engine is synchronous. Install with
``pip install progiter``. For full signatures use ``help(ProgIter)`` and
``help(ProgressManager.__call__)``. Use the iterable as the only positional
argument; pass options by keyword.

Iterate
-------

.. code:: python

    from progiter import ProgIter

    results = [x * x for x in ProgIter(range(5), desc='Compute', mode='log')]
    assert results == [0, 1, 4, 9, 16]

The wrapper counts items yielded, not successful processing. It infers total
from len() or a length hint when available. A length hint is an estimate, not
proof of a total. Pass total= explicitly if known. No context manager is needed
when the source is consumed to exhaustion.
For a generator without a length hint, the total stays unknown unless set:

.. code:: python

    from progiter import ProgIter

    prog = ProgIter((x for x in range(4)), desc='Receive', mode='log')
    assert list(prog) == [0, 1, 2, 3]
    assert prog.n == 4 and prog.status == 'completed'

Compose with Python iterators
-----------------------------

Use ordinary Python operations instead of learning a progress-specific map,
zip, or enumerate. Pass a total if the composed iterator has no known length.

.. code:: python

    from progiter import ProgIter
    xs, ys = [1, 2, 3], [10, 20]
    pairs = ProgIter(zip(xs, ys), total=min(len(xs), len(ys)), mode='log')
    assert [a + b for a, b in pairs] == [11, 22]
    assert list(ProgIter(map(abs, [-1, -2]), total=2, mode='silent')) == [1, 2]

Manual work and confirmed completion
------------------------------------

.. code:: python

    from progiter import ProgIter

    prog = ProgIter(total=12, desc='Download', mode='log')
    for chunk in (b'abc', b'defgh', b'ijkl'):
        # Write the chunk successfully, then report its length.
        prog.update(len(chunk))
    prog.close()
    assert prog.n == 12 and prog.status == 'completed'

update(n=1) adds n, not an absolute count; it starts lazily. step(inc=1)
is a compatibility spelling. update(0) observes without advancing. Do not also call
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

    prog = ProgIter(total=2, mode='log')
    prog.update()
    prog.set_postfix(errors=0, cached=1, refresh=False)
    prog.update()
    prog.close()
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

    pm = ProgressManager(mode='log')
    for group in pm(range(2), desc='Groups'):
        for item in pm(range(3), desc=f'Group {group}'):
            pass

pm(iterable, desc=..., total=..., **options) creates a managed ProgIter.
pm.progiter() and pm.new() are compatibility names for the same factory.
Manager options become task defaults. The task automatically starts and
finishes on exhaustion, so a manager context is not needed. A manager scope
is useful to finalize multiple unfinished tasks together on exit or failure.
Use mode='rich' for optional Rich presentation; mode='auto' selects the
plain terminal/log policy rather than choosing Rich based on installation.
Omitting mode, backend and auto_policy selects plain auto presentation.
Explicit legacy backend/auto_policy selectors retain their historical meaning
when no mode or environment override is supplied. Keep tasks owner-driven; see
collect_updates() below for a thread-safe reporting counter.

Silent measurement versus disabling
------------------------------------

.. code:: python

    from progiter import ProgIter, ProgressManager

    prog = ProgIter(range(3), mode='silent')
    assert list(prog) == [0, 1, 2]
    assert prog.n == 3 and prog.status == 'completed'

    pm = ProgressManager(mode='silent')
    managed = pm(range(3))
    assert list(managed) == [0, 1, 2]
    assert managed.n == 3 and managed.status == 'completed'

    disabled = ProgIter(range(3), enabled=False)
    assert list(disabled) == [0, 1, 2]
    assert disabled.n == 0 and disabled.status == 'created'

Disable is a pass-through: no counts, lifecycle, or output. Silent measurement
retains counts and status without displaying. Global PROGITER_DISABLE overrides
both.

Output and environment
----------------------

Use mode='log' for captured logs, CI, and coding agents, including under a PTY.
The default mode='auto' selects terminal on interactive streams (unless TERM=dumb), log
otherwise. mode='terminal' provides a width-aware single-line display;
mode='legacy' keeps the old formatting. Use it if you depend on legacy
format_message hooks, redraws, or verbose=3 output. mode='jsonl' emits
versioned JSON objects, one per
line, with the same sparse policy as log. mode='silent' keeps measurement
and callbacks without output. mode='rich' is available on ProgressManager
only, requires Rich, and is not a portable environment setting for scripts
that also construct standalone ProgIter tasks. The default destination is stdout; use stream=
(or file=) to select another text stream. Use stderr when stdout carries data.

.. code:: python

    import sys
    from progiter import ProgIter

    for item in ProgIter(range(3), mode='log', stream=sys.stderr):
        print(item)

Terminal presentation
~~~~~~~~~~~~~~~~~~~~~

The terminal renderer adapts to the selected stream's width on each display,
without a background thread. It shows a compact bar and percentage for known
positive totals, exact integer counts for ordinary work, readable durations,
rate, ETA, and the observed final outcome. Narrow windows drop optional fields
before clipping counts or outcomes. Descriptions and postfixes are single-line
and bounded. Set ncols= to override width; otherwise use the output stream's
terminal size, then COLUMNS or 80. One column is reserved to avoid autowrap.
Use clearline=False for newline-delimited terminal snapshots instead of redraws;
prefer mode='log' for sparse captured output.

.. code:: python

    from progiter import ProgIter

    prog = ProgIter(total=1024 * 1024, unit='byte', desc='Transfer',
                    mode='terminal', ncols=80)
    prog.update(512 * 1024)
    prog.update(512 * 1024)
    prog.close()
    assert prog.snapshot().completed == 1024 * 1024

Byte units ('byte', 'bytes', 'B') are displayed using B, KiB, MiB, GiB, etc.
Other units are used verbatim and rates may use decimal engineering prefixes.
These are presentation choices; the snapshot, event schema, and accounting
continue to use unscaled counts and rates. Legacy, log, and JSONL keep their
existing formatting. show_percent, show_times, show_rate, show_eta, show_total,
and show_wall still control the corresponding fields. Terminal formatting uses
standard-library Unicode width estimates and an ASCII bar, not exact grapheme
segmentation; complex emoji and terminal-specific widths are best effort.

Set environment policy before constructing tasks, for example:

.. code:: bash

    PROGITER_MODE=log PROGITER_MIN_INTERVAL=10 PROGITER_MAX_INTERVAL=60 python my_script.py
    PROGITER_MODE=jsonl python my_script.py
    PROGITER_DISABLE=1 python my_script.py
    PROGITER_MAX_PROBE_ITEMS=4 python my_script.py

Explicit task settings override manager defaults, then environment, then
library defaults for plain tasks. PROGITER_DISABLE=1 overrides all enabling.
Legacy backend='progiter' selects plain presentation; backend='rich' selects
Rich; backend='none', measure=True selects silent measurement, and
backend='none' without measure disables measurement. A manager's Rich or
null backend is fixed, so its tasks cannot switch backend via mode.
Explicit Rich/none backends retain their own presentation; conflicting
explicit selectors raise a configuration error. Log intervals are seconds:
min_interval=10 by default, max_interval=max(60, min_interval) by default.
Explicit refresh bypasses the minimum. Automatic records are sparse and include
start and observed outcomes. For short child tasks, log_compact=True omits
the initial text start record but still emits intermediate observations and
every started task's terminal outcome. It does not affect JSONL or callbacks.
Leave it off for top-level tasks that need an immediate start announcement. The max interval is a desired gap at observation
opportunities, not a deadline. A synchronous iterator cannot report while
blocked inside user code or guarantee a wall-clock heartbeat. "No count change"
means only no change between observations, not proof of a stuck process.

Structured observations and events
----------------------------------

Every measuring task has snapshot(), including Rich and silent tasks.
Snapshots are immutable; to_dict() returns a detached JSON-compatible dict.

.. code:: python

    from progiter import ProgIter

    prog = ProgIter(total=12, unit='byte', mode='log')
    prog.update(12)
    prog.close()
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
    prog = ProgIter(total=2, mode='jsonl', stream=stream, task_id='index')
    prog.update(2)
    prog.close()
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
    pm = ProgressManager(mode='silent', event_sink=events.append)
    parent = pm(total=1, task_id='parent')
    parent.begin()
    for item in pm(range(2), parent=parent, unit='image', metadata={'group': 1}):
        pass
    parent.update()
    parent.close()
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
        prog = ProgIter(source(), desc='Receive', mode='log')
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

For independent work with an existing executor, compose with Python's
standard result iterators. This measures delivered results, not worker
completions that are waiting in a buffer.

.. code:: python

    from concurrent.futures import ThreadPoolExecutor
    from progiter import ProgIter

    items = [-3, -1, 2]
    with ThreadPoolExecutor(2) as pool:
        values = list(ProgIter(pool.map(abs, items), total=len(items), mode='log'))
    assert values == [3, 1, 2]

If you need bounded outstanding work, completion-based accounting, and
cooperative idle observations, configure a ProgressMapper. Its map methods
accept only a function and one or more iterables, like Python's map; put all
execution and progress configuration on the mapper itself.

.. code:: python

    import operator
    from progiter.concurrent import ProgressMapper

    mapper = ProgressMapper(max_workers=2, max_pending=4, desc='Compute', mode='log')
    assert list(mapper.map(abs, [-3, -1, 2])) == [3, 1, 2]
    assert list(mapper.map(operator.add, [1, 2, 3], [10, 20])) == [11, 22]

map() is lazy, stops at the shortest input, and returns results in input
order. Source and worker exceptions are delivered in input order too; executor
infrastructure errors can surface immediately. Use map_unordered() for observed
completion order, with arbitrary tie order and immediate observed failures.
Counts reflect successful observed futures, which may be ahead of delivered
results. A total is inferred only when all inputs have len(); otherwise
specify total= on the mapper if known. Full exhaustion completes the task
even if the total was inaccurate. Parallel input consumption can run ahead
of delivery. This is not a drop-in replacement for every aspect of builtin
map, e.g. the Python 3.14 strict option or resuming after a function error.

max_pending=32 bounds outstanding work, including buffered results. The mapper
creates an executor per call unless a caller-owned Executor is supplied.
Use executor='process' for spawn-based processes; put script calls under the
usual if __name__ == '__main__' guard and use picklable functions and arguments.
A manager=pm can be supplied to share an existing display and task defaults.
The older pm.map(...) remains a compatibility API: one source, configuration
on the method, and immediate observed failures even in ordered mode.

Neither a mapper nor a manager scope is necessary when fully consumed. On early
termination, explicitly close the result iterator to cancel queued work and
shut down an owned pool. Running jobs cannot be forcibly cancelled; owned pools
wait for them. Borrowed pools are never shut down; their running jobs may outlive
the iterator.

.. code:: python

    from contextlib import closing
    from progiter.concurrent import ProgressMapper

    mapper = ProgressMapper(mode='log', max_pending=4)
    with closing(mapper.map(abs, range(100))) as results:
        assert next(results) == 0

While waiting for workers, the mapper polls every poll_interval=1.0 seconds by
default (None disables polling). This lets the owner observe idle time without
a background progress thread; it does not force an emitted record, interrupt
a blocked source iterator, or run while the consumer processes a result.
Disabled progress still runs the work but does not poll for progress.

Call pm.write(message) on the progress owner for an informational message
on the manager's default stream: legacy text on a fresh line, sanitized log
text, JSONL info, or Rich console output. Silent/disabled managers suppress
it. Do not mix arbitrary print/log records into a structured stream. It is
not a global logging interceptor. Nested contexts of the same manager keep
the outer scope active; only the outermost exit closes its remaining tasks.
Keep manager lifetimes in one thread or non-overlapping async scopes. Separate
Rich managers sharing a live display still share its console.

Threaded manual reporting
-------------------------

Prefer standard executor result iteration or ProgressMapper when each worker returns a result. If existing worker code
needs to report sub-job increments, use a manual task's collect_updates().
Only the returned counter is thread-safe, not ProgIter itself.

.. code:: python

    from concurrent.futures import ThreadPoolExecutor, as_completed
    from progiter import ProgIter

    with ProgIter(total=6, desc='Work', mode='log') as prog:
        with prog.collect_updates() as updates:
            def work(n):
                for _ in range(n):
                    # Report completed work (not scheduled work).
                    updates.update()

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(work, n) for n in (2, 4)]
                for future in as_completed(futures):
                    future.result()
                    updates.drain()
    assert prog.n == 6 and prog.status == 'completed'

Workers call updates.update(n) with a nonnegative integer. The owner calls
drain() to transfer pending counts to the task; it returns the drained count.
A zero batch is an idle observation. Drain periodically for live feedback;
otherwise increments remain pending until the counter closes. Neither workers
nor a background thread invoke progress rendering. Join producers before
closing the counter: late updates raise RuntimeError. close() seals and drains
the counter, not the task; use an enclosing task context for lifecycle. Do not
reset or close the task before the counter. Delivery errors propagate and seal
the counter; a possibly applied batch must not be retried. This adapter is
for threads in one process, not multiprocessing or overlapping async scopes.

File and stream transfers
-------------------------

Use a manual task's wrap_stream(file) to count actual returned reads and
writes. Keep the source/sink and progress lifetimes explicit.

.. code:: python

    from io import BytesIO
    from progiter import ProgIter

    with BytesIO(b'hello world') as raw:
        with ProgIter(total=11, unit='byte', desc='Read', mode='log') as prog:
            reader = prog.wrap_stream(raw)
            assert reader.read(5) == b'hello'
            assert reader.read() == b' world'
    assert prog.n == 11 and prog.status == 'completed'

Binary streams count bytes and text streams count characters, not encoded
bytes. Choose the unit and total explicitly. Supported operations are read,
read1, readline, readlines, readinto, readinto1, write, and line iteration,
provided the underlying file supports them. Partial reads/writes count their
actual returned length; None and empty results count zero. A raising I/O
call counts nothing, even if it has partial side effects. Counts reflect
transfers, not file position or durable writes. Rereading counts again.
The adapter is deliberately not a transparent IOBase replacement; use
reader.raw for unmetered operations such as seek, flush, and close. Manage the
raw file separately. Do not reuse the adapter after task reset or termination,
nor call its counted methods from a worker thread. Use a task context to
record I/O exceptions as failures.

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
when you only need one task. General concurrent mutation and a background heartbeat are not supported.
Use collect_updates() for synchronized producer reporting.
