|GithubActions| |ReadTheDocs| |Pypi| |Downloads| |Codecov|

ProgIter
========

Fast, synchronous progress reporting for Python, with no mandatory runtime
dependencies. Use the same API for a single loop, manually reported work,
multiple tasks, async sources, concurrent work, and captured logs.

.. code:: python

    from progiter import ProgIter

    for item in ProgIter(range(100), desc='Processing'):
        pass

Install with ``pip install progiter``. ProgIter does not start a background
thread; the optional Rich manager backend provides live presentation when
requested or selected by the historical automatic backend policy.

The core works without a compiler. Optional native acceleration is an
experimental build-time opt-in, loaded only for eligible synchronous runs.
Set ``PROGITER_DISABLE_NATIVE=1`` to force the portable Python implementation.
There are no API changes or mandatory dependencies. See the development
performance notes in ``docs/planning/progiter_3_native_integration.md``.
Native builds target the CPython 3.10 stable ABI (``cp310-abi3``); the
compiler-free wheel and pure-Python fallback remain available. The maintained
Rust ``no_std`` accelerator is available as a Linux qualification build with
``PROGITER_BUILD_NATIVE=rust``; the independent C reference uses
``PROGITER_BUILD_NATIVE=c`` (``=1`` remains a legacy C alias). See
``native/README.md`` for build requirements, safety policy, and qualification.
No native wheel publication is enabled by this development step.

Progress for logs and coding agents
-----------------------------------

.. code:: python

    from progiter import ProgIter

    for item in ProgIter(range(100), desc='Index images', mode='log'):
        pass

Log mode emits sparse append-only start, progress, and final outcome records,
with no carriage-return redraws. Use ``mode='auto'`` to select by stream
capability, or force log mode even under a pseudo-terminal:

.. code:: bash

    PROGITER_MODE=log PROGITER_MIN_INTERVAL=10 PROGITER_MAX_INTERVAL=60 python my_script.py
    PROGITER_DISABLE=1 python my_script.py

The historical format remains the default. Intervals are in seconds and are
not wall-clock guarantees: synchronous progress observes work only when code
returns to it. Explicit refresh bypasses automatic log throttling. The default
output is stdout; use ``stream=sys.stderr`` for scripts whose stdout is data.

Default adaptive sampling keeps checking for workload changes throughout a
run. ``max_probe_items=16`` (or ``PROGITER_MAX_PROBE_ITEMS``) bounds the gap
between clock probes in items, not seconds. Smaller gaps favor responsiveness;
``homogeneous=True`` opts into unbounded adaptive gaps for uniform workloads.

Manual work and lifecycle
-------------------------

.. code:: python

    from progiter import ProgIter

    prog = ProgIter(total=3, desc='Work', mode='log')
    for item in range(3):
        # Report work after it succeeds.
        prog.update()
        prog.set_postfix(errors=0, refresh=False)
    prog.close()
    assert prog.n == 3 and prog.status == 'completed'

An iterator counts yielded items and finalizes on exhaustion. Manual updates
count explicitly reported work. No context manager is required for either
ordinary iteration or explicit manual closure. Use a context manager to record
exceptions and early termination;
``close()`` does not imply successful completion. After a run finishes,
``reset()`` prepares a new run but does not rewind a consumed iterator.

Multiple tasks and silent measurement
-------------------------------------

.. code:: python

    from progiter import ProgressManager

    pm = ProgressManager(mode='log')
    for group in pm(range(2), desc='Groups'):
        for item in pm(range(3), desc=f'Group {group}'):
            pass

.. code:: python

    from progiter import ProgIter

    prog = ProgIter(range(3), mode='silent')
    assert list(prog) == [0, 1, 2]
    assert prog.n == 3 and prog.status == 'completed'

All measuring backends share the same counting and lifecycle. Use
``mode='silent'`` to keep measurements without output, or ``enabled=False``
for non-measuring pass-through. For optional Rich output, install Rich and
use ``ProgressManager(mode='rich')``. Explicit ``mode='auto'`` selects the
plain terminal or log renderer. Historical backend options remain supported.
The dependency-free terminal renderer adapts to the output stream's width,
shows a compact progress bar, readable durations and rates, and explicit final
outcomes. Use ``unit='byte'`` for IEC byte display and ``ncols=80`` for a fixed
width; snapshots still contain the original counts. ``mode='legacy'`` preserves
the historical format. The default selection has not changed in this milestone.

Async and executor integration
------------------------------

Wrap async sources using ``async for item in ProgIter(source)``. For ordinary
mapping, compose with standard Python operations, e.g.
``ProgIter(map(fn, items), total=len(items))`` or wrap an existing executor's
result iterator. No specialized progress mapping API is needed for that.
For bounded parallel execution, configure a mapper once:

.. code:: python

    from progiter.concurrent import ProgressMapper

    mapper = ProgressMapper(max_workers=2, desc='Compute', mode='log')
    values = list(mapper.map(abs, [-1, -2, 3]))
    assert values == [1, 2, 3]

The mapper counts successful observed future results, limits outstanding
work with ``max_pending``, and returns input-ordered results and errors.
It accepts multiple iterables; ``map_unordered`` is available for completion
order. Use ``executor='process'`` for spawned process workers or supply an
existing executor. An existing progress manager is optional. Close a partially
consumed map iterator to release its owned pool. See the installed guide for
ownership and cancellation details. The earlier ``pm.map`` remains compatible.
``pm.write`` routes informational messages through the manager's policy.

Manual thread reporting and stream transfers
--------------------------------------------

For existing threaded workers that report partial work, create an owner-drained
counter with ``prog.collect_updates()``. Workers call ``updates.update(n)``;
the owner drains pending increments with ``updates.drain()``. The counter
context seals and drains on exit. Use the surrounding task context to finalize
progress, and join producers before closing the counter. No background thread
or worker-side rendering is needed.

For I/O, count actual returned reads and writes with ``prog.wrap_stream(file)``.
Binary streams count bytes and text streams count characters. The adapter
borrows the file; the caller retains responsibility for closing it. Both
adapters are described in the installed guide.

For many short child tasks, ``mode='log', log_compact=True`` omits initial
text start records while preserving terminal outcomes and structured events.
Keep normal start announcements for long-running top-level tasks.

Structured progress for programs and agents
-------------------------------------------

.. code:: python

    from progiter import ProgIter

    prog = ProgIter(total=3, desc='Compute', mode='jsonl')
    prog.update(3)
    prog.close()
    stats = prog.snapshot()
    assert stats.completed == 3 and stats.status == 'completed'

Use ``mode='jsonl'`` or ``PROGITER_MODE=jsonl`` for versioned structured events
on a dedicated stream. Use ``event_sink=events.append`` to consume events in
Python, including with a silent measuring manager. Snapshot timing and rate
freshness are explicit; the library never claims that a sampled idle task is
stuck. See the installed guide for the schema and lifecycle contract.

Documentation without internet access
-------------------------------------

.. code:: bash

    python -m progiter --help
    python -m progiter --examples

The installed guide covers the API, lifecycle, output modes, environment
configuration, and compatibility aliases. The same guide is available in the
`source tree <https://github.com/Erotemic/progiter/blob/main/progiter/quickstart.rst>`_
and `online documentation <https://progiter.readthedocs.io/en/latest/>`_.
Use ``help(ProgIter)`` and ``help(ProgressManager.__call__)`` for signatures.
The examples are tested. ProgIter supports familiar tqdm-style calls, but is
not a complete implementation of tqdm. See the guide for limitations.

The `ubelt`_ library ships its own copy of ProgIter; the two implementations
are distinct and generally kept in sync.

.. _ubelt: https://github.com/Erotemic/ubelt


.. |Travis| image:: https://img.shields.io/travis/Erotemic/progiter/master.svg?label=Travis%20CI
   :target: https://travis-ci.org/Erotemic/progiter?branch=master
.. |Codecov| image:: https://codecov.io/github/Erotemic/progiter/badge.svg?branch=master&service=github
   :target: https://codecov.io/github/Erotemic/progiter?branch=master
.. |Appveyor| image:: https://ci.appveyor.com/api/projects/status/github/Erotemic/progiter?branch=master&svg=True
   :target: https://ci.appveyor.com/project/Erotemic/progiter/branch/master
.. |Pypi| image:: https://img.shields.io/pypi/v/progiter.svg
   :target: https://pypi.python.org/pypi/progiter
.. |Downloads| image:: https://img.shields.io/pypi/dm/progiter.svg
   :target: https://pypistats.org/packages/progiter
.. |CircleCI| image:: https://circleci.com/gh/Erotemic/progiter.svg?style=svg
    :target: https://circleci.com/gh/Erotemic/progiter
.. |ReadTheDocs| image:: https://readthedocs.org/projects/progiter/badge/?version=latest
    :target: http://progiter.readthedocs.io/en/latest/
.. |GithubActions| image:: https://github.com/Erotemic/progiter/actions/workflows/tests.yml/badge.svg?branch=main
    :target: https://github.com/Erotemic/progiter/actions?query=branch%3Amain
