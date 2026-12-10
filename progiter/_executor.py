"""Owner-driven, bounded executor adapters (imported only on demand)."""
from __future__ import annotations

from concurrent.futures import (Executor, Future, ThreadPoolExecutor,
                                ProcessPoolExecutor, wait, FIRST_COMPLETED)
import math
from typing import Any, Callable, Iterable, Iterator, TypeVar

from progiter.progiter import _infer_length

_T = TypeVar('_T')
_R = TypeVar('_R')


def executor_map(manager: Any, function: Callable[[_T], _R], iterable: Iterable[_T], *,
                 executor: str | Executor = 'thread', max_workers: int | None = None,
                 max_pending: int = 32, ordered: bool = True,
                 poll_interval: float | None = 1.0,
                 **progress_kw: Any) -> Iterator[_R]:
    """Lazily submit one future per input, with bounded unconsumed work."""
    if (not isinstance(max_pending, int) or isinstance(max_pending, bool)
            or max_pending < 1):
        raise ValueError('max_pending must be a positive integer')
    if poll_interval is not None and (not math.isfinite(poll_interval) or poll_interval <= 0):
        raise ValueError('poll_interval must be positive or None')
    owned = isinstance(executor, str)
    if owned:
        if executor not in {'thread', 'process'}:
            raise ValueError("executor must be 'thread', 'process', or an Executor")
    elif not isinstance(executor, Executor):
        raise TypeError("executor must be 'thread', 'process', or an Executor")
    elif max_workers is not None:
        raise ValueError('max_workers is only for an owned executor')
    if 'total' not in progress_kw or progress_kw['total'] is None:
        progress_kw['total'] = _infer_length(iterable)

    # This task counts successful observed results, not yielded inputs.
    prog = manager.progiter(**progress_kw)
    pending: dict[Future[_R], int] = {}
    ready: dict[int, _R] = {}
    pool: Executor | None = None
    original: BaseException | None = None
    try:
        with prog:
            if executor == 'thread':
                pool = ThreadPoolExecutor(max_workers=max_workers)
            elif executor == 'process':
                # Forking a process with a live Rich display or application
                # threads is unsafe. Spawn is explicit and portable; callers
                # needing another context may supply their own executor.
                import multiprocessing
                pool = ProcessPoolExecutor(max_workers=max_workers,
                                           mp_context=multiprocessing.get_context('spawn'))
            else:
                assert isinstance(executor, Executor)
                pool = executor
            source = iter(iterable)
            submitted = next_result = 0
            exhausted = False
            while not prog.finished:
                # Include completed-but-not-yet-yielded results in the bound;
                # a slow first item must not cause unbounded ordered buffering.
                while not exhausted and len(pending) + len(ready) < max_pending:
                    try:
                        item = next(source)
                    except StopIteration:
                        exhausted = True
                        break
                    pending[pool.submit(function, item)] = submitted
                    submitted += 1
                # Drain ready results first. In unordered mode, dict insertion
                # order preserves the observed batch order (ties arbitrary).
                if ready and (not ordered or next_result in ready):
                    index = next_result if ordered else next(iter(ready))
                    result = ready.pop(index)
                    next_result += 1
                    yield result
                    continue
                if not pending:
                    break
                done, _ = wait(pending, return_when=FIRST_COMPLETED,
                               timeout=poll_interval if prog.enabled else None)
                if not done:
                    # The owner is waiting, so it can observe elapsed time
                    # without a background heartbeat or a fabricated count.
                    prog.update(0)
                    continue
                for future in sorted(done, key=pending.__getitem__):
                    index = pending.pop(future)
                    # Failure propagates on observation even in ordered mode.
                    ready[index] = future.result()
                    prog.update()
    except BaseException as error:
        original = error
        raise
    finally:
        # Task finalization happens before potentially waiting for owned
        # workers. Never shut down a caller-owned executor.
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
