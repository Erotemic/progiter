"""Opt-in manual adapters. Neither adapter changes the iterator hot path."""
from __future__ import annotations

from typing import Any, Generic, IO, Iterator, TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from progiter.progiter import ProgIter

_S = TypeVar('_S', str, bytes)


class _ManualRun:
    """Bind an adapter to a particular manual run and its owner thread."""

    def __init__(self, prog: ProgIter[Any]) -> None:
        from threading import current_thread
        if prog.iterable is not None or prog._iteration_active:
            raise ValueError('Manual progress adapters require a task without an iterable')
        if prog.finished:
            raise RuntimeError('ProgIter has finished; call reset() before creating an adapter')
        self.prog = prog
        self.run_id = prog._event_identity()[1]
        self.owner = current_thread()

    def check_owner(self) -> None:
        from threading import current_thread
        if current_thread() is not self.owner:
            raise RuntimeError('Only the progress owner thread may use this operation')

    def check(self) -> None:
        self.check_owner()
        prog = self.prog
        if prog._event_run_id != self.run_id or prog.finished:
            raise RuntimeError('Progress adapter belongs to a finished or reset run')
        if prog.iterable is not None or prog._iteration_active:
            raise RuntimeError('Progress adapter requires a manual task')


class ProgressUpdates:
    """Thread-safe increments, drained into one manual task by its owner.

    Workers may call update(n) only. The owner calls drain() periodically and
    close() once producers have stopped; close() seals and drains atomically.
    The context manager closes the counter, not the task. Use it inside a
    ProgIter context to record failures and final outcomes. No background
    thread, unbounded queue, or worker-side renderer invocation is involved.
    """

    def __init__(self, prog: ProgIter[Any]) -> None:
        from threading import Lock
        self._run = _ManualRun(prog)
        self._lock = Lock()
        self._pending = 0
        self._closed = False
        self._enabled = prog.enabled

    def update(self, n: int = 1) -> None:
        """Report n successfully processed units from any thread."""
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            raise ValueError('ProgressUpdates.update(n) requires a nonnegative integer')
        with self._lock:
            if self._closed:
                raise RuntimeError('ProgressUpdates is closed')
            if self._enabled:
                self._pending += n

    def _take(self, *, close: bool) -> int | None:
        self._run.check_owner()
        with self._lock:
            if self._closed:
                if close:
                    return None
                raise RuntimeError('ProgressUpdates is closed')
            count = self._pending
            self._pending = 0
            if close:
                self._closed = True
        return count

    def _apply(self, count: int) -> int:
        try:
            self._run.check()
            self._run.prog.update(count)
        except BaseException:
            # A sink may fail after the count was applied. Do not retry a
            # possibly applied batch or keep accepting unobservable updates.
            with self._lock:
                self._closed = True
                self._pending = 0
            raise
        return count

    def drain(self) -> int:
        """Apply pending increments on the owner; return the drained count.

        A zero batch still offers an idle observation. Concurrent increments
        arriving during delivery are retained for the next drain. A delivery
        failure seals this counter; batches must not be retried blindly.
        """
        count = self._take(close=False)
        assert count is not None
        return self._apply(count)

    def close(self) -> None:
        """Seal against new producers and apply the remaining batch once."""
        count = self._take(close=True)
        if count is not None:
            self._apply(count)

    def __enter__(self) -> ProgressUpdates:
        self._run.check()
        with self._lock:
            if self._closed:
                raise RuntimeError('ProgressUpdates is closed')
        try:
            self._run.prog.begin()
        except BaseException:
            with self._lock:
                self._closed = True
                self._pending = 0
            raise
        return self

    def __exit__(self, exc_type: Any, exc_value: BaseException | None, exc_tb: Any) -> None:
        try:
            self.close()
        except BaseException as cleanup_error:
            if exc_value is None:
                raise
            add_note = getattr(exc_value, 'add_note', None)
            if callable(add_note):
                add_note(f'ProgressUpdates cleanup failed: {cleanup_error!r}')


class ProgressStream(Generic[_S]):
    """Borrowed, counted read/write operations on a manual progress task.

    This is a narrow file-like adapter, not an IOBase replacement. Access
    raw for non-counted operations and manage its lifetime separately. Binary
    streams count bytes, text streams count characters, including newlines.
    Counts reflect returned transfers, not attempted work, raw device traffic,
    file position, or durable writes.
    """

    def __init__(self, prog: ProgIter[Any], stream: IO[_S]) -> None:
        self._run = _ManualRun(prog)
        self.raw = stream

    def _before(self) -> None:
        self._run.check()
        if not self._run.prog.started:
            self._run.prog.begin()

    def _count(self, count: int | None) -> None:
        self._run.prog.update(0 if count is None else count)

    def _read(self, method: str, *args: Any, **kwargs: Any) -> Any:
        self._before()
        result = getattr(self.raw, method)(*args, **kwargs)
        self._count(None if result is None else len(result))
        return result

    def read(self, *args: Any, **kwargs: Any) -> _S | None:
        """Count returned bytes or characters, including short reads."""
        return self._read('read', *args, **kwargs)

    def read1(self, *args: Any, **kwargs: Any) -> _S | None:
        return self._read('read1', *args, **kwargs)

    def readline(self, *args: Any, **kwargs: Any) -> _S | None:
        return self._read('readline', *args, **kwargs)

    def readlines(self, *args: Any, **kwargs: Any) -> list[_S]:
        self._before()
        result = self.raw.readlines(*args, **kwargs)
        self._count(sum(map(len, result)))
        return result

    def _transfer(self, method: str, *args: Any, **kwargs: Any) -> int | None:
        self._before()
        result = getattr(self.raw, method)(*args, **kwargs)
        self._count(result)
        return result

    def readinto(self, buffer: Any) -> int | None:
        """Count the reported length, not the buffer capacity."""
        return self._transfer('readinto', buffer)

    def readinto1(self, buffer: Any) -> int | None:
        return self._transfer('readinto1', buffer)

    def write(self, data: Any) -> int | None:
        """Count the reported write length, not the input length."""
        return self._transfer('write', data)

    def __iter__(self) -> Iterator[_S]:
        self._before()
        iterator = iter(self.raw)
        while True:
            self._before()
            try:
                value = next(iterator)
            except StopIteration:
                return
            self._count(len(value))
            yield value
