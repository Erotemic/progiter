"""Owner-driven, bounded executor adapters (imported only on demand)."""
from __future__ import annotations

from concurrent.futures import (Executor, Future, ThreadPoolExecutor,
                                ProcessPoolExecutor, wait, FIRST_COMPLETED)
import math
from typing import Any, Callable, Generator, Iterable, TypeVar

from progiter.progiter import _infer_length

_T = TypeVar('_T')
_R = TypeVar('_R')


def executor_map(manager: Any, function: Callable[[_T], _R], iterable: Iterable[_T], *,
                 executor: str | Executor = 'thread', max_workers: int | None = None,
                 max_pending: int = 32, ordered: bool = True,
                 poll_interval: float | None = 1.0,
                 **progress_kw: Any) -> Generator[_R, None, None]:
    """Compatibility entry point: single source, fail on observed errors."""
    validate_execution(executor, max_workers, max_pending, poll_interval)
    if progress_kw.get('total') is None:
        progress_kw['total'] = _infer_length(iterable)
    def arguments():
        for item in iterable:
            yield (item,)

    yield from _map_arguments(manager, function, arguments(),
                          executor=executor, max_workers=max_workers,
                          max_pending=max_pending, ordered=ordered,
                          poll_interval=poll_interval, ordered_errors=False,
                          progress_kw=progress_kw)


def validate_execution(executor: str | Executor, max_workers: int | None,
                       max_pending: int, poll_interval: float | None) -> None:
    if (not isinstance(max_pending, int) or isinstance(max_pending, bool)
            or max_pending < 1):
        raise ValueError('max_pending must be a positive integer')
    if poll_interval is not None and (not math.isfinite(poll_interval) or poll_interval <= 0):
        raise ValueError('poll_interval must be positive or None')
    if isinstance(executor, str):
        if executor not in {'thread', 'process'}:
            raise ValueError("executor must be 'thread', 'process', or an Executor")
    elif not isinstance(executor, Executor):
        raise TypeError("executor must be 'thread', 'process', or an Executor")
    elif max_workers is not None:
        raise ValueError('max_workers is only for an owned executor')
    if max_workers is not None and (not isinstance(max_workers, int) or
                                    isinstance(max_workers, bool) or max_workers < 1):
        raise ValueError('max_workers must be a positive integer or None')


def _map_arguments(manager: Any, function: Callable[..., _R],
                   arguments: Iterable[tuple[Any, ...]], *,
                   executor: str | Executor, max_workers: int | None,
                   max_pending: int, ordered: bool, poll_interval: float | None,
                   ordered_errors: bool, progress_kw: dict[str, Any]) -> Generator[_R, None, None]:
    """One bounded execution engine for both public interfaces.

    In the configured ordered mapper, a source/submission/worker exception occupies its
    input position. No new jobs are submitted after observing such an error.
    Compatibility and unordered calls retain fail-on-observation semantics.
    """
    validate_execution(executor, max_workers, max_pending, poll_interval)
    owned = isinstance(executor, str)
    prog = manager.progiter(**progress_kw)
    pending: dict[Future[_R], int] = {}
    ready: dict[int, tuple[bool, Any]] = {}
    pool: Executor | None = None
    original: BaseException | None = None
    defer_errors = ordered and ordered_errors
    try:
        with prog:
            if executor == 'thread':
                pool = ThreadPoolExecutor(max_workers=max_workers)
            elif executor == 'process':
                import multiprocessing
                pool = ProcessPoolExecutor(max_workers=max_workers,
                                           mp_context=multiprocessing.get_context('spawn'))
            else:
                assert isinstance(executor, Executor)
                pool = executor
            source = iter(arguments)
            submitted = next_result = 0
            exhausted = False
            while not prog.finished:
                # The bound includes buffered outcomes, not only futures.
                while not exhausted and len(pending) + len(ready) < max_pending:
                    try:
                        args = next(source)
                    except StopIteration:
                        exhausted = True
                        break
                    except Exception as error:
                        if not defer_errors:
                            raise
                        ready[submitted] = (False, error)
                        exhausted = True
                        break
                    try:
                        future = pool.submit(function, *args)
                    except Exception as error:
                        # A submission failure also occupies an input position
                        # in the configured ordered mapper. Do not discard
                        # earlier successful results from a borrowed pool.
                        if not defer_errors:
                            raise
                        ready[submitted] = (False, error)
                        exhausted = True
                        break
                    pending[future] = submitted
                    submitted += 1
                if ready and (not ordered or next_result in ready):
                    index = next_result if ordered else next(iter(ready))
                    success, result = ready.pop(index)
                    next_result += 1
                    if not success:
                        raise result
                    yield result
                    continue
                if not pending:
                    if ordered_errors and exhausted and not ready:
                        # Configured mapping owns its work source. Exhaustion,
                        # not a possibly inaccurate total, establishes success.
                        prog._finish('completed')
                    break
                done, _ = wait(pending, return_when=FIRST_COMPLETED,
                               timeout=poll_interval if prog.enabled else None)
                if not done:
                    prog.update(0)
                    continue
                for future in sorted(done, key=pending.__getitem__):
                    index = pending.pop(future)
                    try:
                        result = future.result()
                    except BaseException as error:
                        if not defer_errors:
                            raise
                        ready[index] = (False, error)
                        exhausted = True
                    else:
                        ready[index] = (True, result)
                        prog.update()
    except BaseException as error:
        original = error
        raise
    finally:
        try:
            for future in pending:
                future.cancel()
            if owned and pool is not None:
                pool.shutdown(wait=True, cancel_futures=True)
        except BaseException as cleanup_error:
            if original is None:
                raise
            if hasattr(original, 'add_note'):
                original.add_note(f'ProgIter executor cleanup failed: {cleanup_error!r}')
