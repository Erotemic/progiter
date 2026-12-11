"""Optional execution adapter; ordinary ProgIter needs no executor.

Configure execution and progress once, then use map(function, *iterables).
"""
from __future__ import annotations

from concurrent.futures import Executor
from typing import Any, Callable, Generator, Iterable, Sized, TypeVar, cast

from progiter._executor import _map_arguments, validate_execution
from progiter._log import requested_mode
from progiter.manager import ProgressManager

_R = TypeVar('_R')
__all__ = ['ProgressMapper']


class ProgressMapper:
    """Configure bounded, owner-driven parallel mapping.

    ``map(fn, xs, ys)`` returns a lazy iterator in input order, stopping at
    the shortest input. ``map_unordered`` delivers observed completions.
    Each call owns a new pool unless an existing Executor was supplied.
    No manager or mapper context is necessary when consuming to exhaustion.
    Close a retained result iterator on early exit for deterministic cleanup.

    Args:
        executor: 'thread', 'process' (spawn), or a borrowed Executor.
        max_workers: Worker count for an owned executor.
        max_pending: Bound on submitted, unconsumed outcomes.
        poll_interval: Seconds between cooperative idle observations, or None.
        manager: Optional existing ProgressManager for coordinated display.
        **progress_options: Options for the manual task (desc, total, mode,
            stream, event_sink, etc.). With no manager, mode selects its
            presentation, defaulting to auto or the environment override.

    Success counts reflect observed successful futures, not delivery order.
    Ordered mapping defers source, submission and worker exceptions until their input
    position; unordered mapping propagates observed failures immediately.
    Input iterables may be consumed ahead of delivery, within max_pending.
    Running jobs cannot be forcibly cancelled; an owned pool joins them.
    """

    def __init__(self, *, executor: str | Executor = 'thread',
                 max_workers: int | None = None, max_pending: int = 32,
                 poll_interval: float | None = 1.0,
                 manager: ProgressManager | None = None,
                 **progress_options: Any) -> None:
        validate_execution(executor, max_workers, max_pending, poll_interval)
        if manager is not None and not isinstance(manager, ProgressManager):
            raise TypeError('manager must be a ProgressManager or None')
        if 'iterable' in progress_options:
            raise TypeError('Pass input iterables to map(), not ProgressMapper()')
        self.executor = executor
        self.max_workers = max_workers
        self.max_pending = max_pending
        self.poll_interval = poll_interval
        self.manager = manager
        self._progress_options = progress_options.copy()

    def map(self, function: Callable[..., _R], iterable: Iterable[Any], /,
            *iterables: Iterable[Any]) -> Generator[_R, None, None]:
        """Apply function to items in input order, stopping at the shortest input."""
        return self._iterate(function, (iterable, *iterables), ordered=True)

    def map_unordered(self, function: Callable[..., _R], iterable: Iterable[Any], /,
                      *iterables: Iterable[Any]) -> Generator[_R, None, None]:
        """Apply function, delivering results in observed completion order."""
        return self._iterate(function, (iterable, *iterables), ordered=False)

    def _iterate(self, function: Callable[..., _R], iterables: tuple[Iterable[Any], ...],
                 *, ordered: bool) -> Generator[_R, None, None]:
        options = self._progress_options.copy()
        if options.get('total') is None:
            # Only infer when every source has a length. Hints may be guesses;
            # don't introspect map/zip internals or consume an input to count it.
            try:
                # len() is the runtime check for the optional Sized protocol.
                options['total'] = min(len(cast(Sized, source)) for source in iterables)
            except (TypeError, OverflowError):
                options['total'] = None
        manager = self.manager
        if manager is None:
            mode = requested_mode(options.pop('mode', None)) or 'auto'
            manager = ProgressManager(mode=mode,
                                      stream=options.get('file', options.get('stream')),
                                      enabled=options.get('enabled', True))
        def arguments():
            yield from zip(*iterables)

        yield from _map_arguments(manager, function, arguments(),
                                  executor=self.executor, max_workers=self.max_workers,
                                  max_pending=self.max_pending, ordered=ordered,
                                  poll_interval=self.poll_interval, ordered_errors=True,
                                  progress_kw=options)
