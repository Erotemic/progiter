r"""
Progress Manager
----------------

This is watch.utils.manager ported from geowatch.

CommandLine:
    DEMO_PROGRESS=1 xdoctest -m progiter.manager __doc__

Example:
    >>> # xdoctest: +REQUIRES(env:DEMO_PROGRESS)
    >>> print('First a simple example')
    >>> from progiter.manager import ProgressManager
    >>> import time
    >>> iterable = range(1000)
    >>> pman = ProgressManager()
    >>> with pman:
    >>>     for item in pman.progiter(iterable, desc='big loop'):
    >>>         time.sleep(0.005)


Example:
    >>> # xdoctest: +REQUIRES(env:DEMO_PROGRESS)
    >>> print('Choose your backend!')
    >>> from progiter.manager import ProgressManager
    >>> import time
    >>> iterable = range(1000)
    >>> print('threaded rich backend')
    >>> pman = ProgressManager(backend='rich')
    >>> with pman:
    >>>     for item in pman.progiter(iterable, desc='big loop'):
    >>>         time.sleep(0.005)
    >>> ...
    >>> print('unthreaded progiter backend')
    >>> pman = ProgressManager(backend='progiter')
    >>> with pman:
    >>>     for item in pman.progiter(iterable, desc='big loop'):
    >>>         time.sleep(0.005)

Example:
    >>> # xdoctest: +REQUIRES(env:DEMO_PROGRESS)
    >>> print('Now a more complex example')
    >>> from progiter.manager import ProgressManager
    >>> import time
    >>> delay = 0.01
    >>> # Can use plain progiter or rich
    >>> # The usecase for plain progiter is when threads / live output
    >>> # is not desirable and you just want plain stdout progress
    >>> for backend in ['rich', 'progiter']:
    >>>     print(f'\n\n -- starting {backend} --\n\n')
    >>>     pman = ProgressManager(backend=backend)
    >>>     with pman:
    >>>         pbar1 = pman.progiter(range(5), desc='outer loop', verbose=3)
    >>>         for i in pbar1:
    >>>             pbar1.set_postfix(f'\\[step {i}]', refresh=False)
    >>>             for j1 in pman.progiter(range(100), desc=f'prepare inner loop {i}', transient=True):
    >>>                 time.sleep(delay / 3)
    >>>             for j2 in pman.progiter(range(100), desc=f'execute inner loop {i}'):
    >>>                 time.sleep(delay)
    >>>             for j3 in pman.progiter(range(100), desc=f'shutdown inner loop {i}', transient=True):
    >>>                 time.sleep(delay / 3)
"""
from __future__ import annotations

import contextvars
import importlib.util
import os
import sys
import time
import weakref
from datetime import timedelta
from types import TracebackType
from typing import Any, AsyncIterable, Callable, Iterable, Iterator, Literal, Type, TypeVar
from concurrent.futures import Executor

from progiter.progiter import ProgIter, ProgressStatus, _T
from progiter._events import SCHEMA_VERSION, write_json_record
from progiter._log import (clean_text, encode_record, globally_disabled,
                          requested_mode, resolve_mode, write_record)

_M = TypeVar('_M', bound='BaseProgIterManager')
_PM = TypeVar('_PM', bound='ProgressManager')
_R = TypeVar('_R')
_MP = TypeVar('_MP', bound='ManagedProgIter[Any]')


__all__ = ['ProgressManager']


def _coerce_envflag(value: Any) -> bool:
    """
    Coerce common environment variable truthy / falsy strings.

    Example:
        >>> from progiter.manager import _coerce_envflag
        >>> assert _coerce_envflag('1') is True
        >>> assert _coerce_envflag('true') is True
        >>> assert _coerce_envflag('0') is False
        >>> assert _coerce_envflag('false') is False
        >>> assert _coerce_envflag('') is False
        >>> assert _coerce_envflag('unexpected') is True
    """
    value = str(value).strip().lower()
    if value in {'', '0', 'false', 'no', 'off'}:
        return False
    if value in {'1', 'true', 'yes', 'on'}:
        return True
    return bool(value)


def _coerce_choice(value: Any, choices: set[str], name: str) -> str:
    """Validate a small string-valued policy."""
    value = str(value).strip().lower()
    if value not in choices:
        raise KeyError(f'{name}={value!r} must be one of {sorted(choices)!r}')
    return value


def _rich_is_available() -> bool:
    """
    Check whether rich is importable without importing it.

    Example:
        >>> from progiter.manager import _rich_is_available
        >>> assert isinstance(_rich_is_available(), bool)
    """
    return importlib.util.find_spec('rich') is not None


def _detect_notebook() -> bool:
    """
    Best-effort notebook detection used only by backend='auto'.

    Example:
        >>> from progiter.manager import _detect_notebook
        >>> assert isinstance(_detect_notebook(), bool)
    """
    try:
        builtins_obj: Any = __builtins__
        get_ipython = builtins_obj.get('get_ipython')
    except AttributeError:
        get_ipython = getattr(__builtins__, 'get_ipython', None)
    if get_ipython is None:
        return False
    try:
        shell = get_ipython()
    except Exception:
        return False
    if shell is None:
        return False
    shell_name = shell.__class__.__name__
    return shell_name in {'ZMQInteractiveShell', 'Shell'}


def _stream_is_tty(stream: Any = None) -> bool:
    """
    Check if a stream appears to be interactive.

    Example:
        >>> from progiter.manager import _stream_is_tty
        >>> assert isinstance(_stream_is_tty(None), bool)
    """
    if stream is None:
        stream = getattr(sys, 'stderr', None)
    isatty = getattr(stream, 'isatty', None)
    if isatty is None:
        return False
    try:
        return bool(isatty())
    except Exception:
        return False


# If truthy disable all threaded rich options
# In backend='auto' this now means avoiding threaded rich options
PROGITER_NOTHREAD: bool | str = os.environ.get('PROGITER_NOTHREAD', 'auto')
if str(PROGITER_NOTHREAD).strip().lower() == 'auto':
    # Use rich outside of slurm
    PROGITER_NOTHREAD = bool(os.environ.get('SLURM_JOBID', ''))
else:
    PROGITER_NOTHREAD = _coerce_envflag(PROGITER_NOTHREAD)


LIVE_PROGRESS_MANAGERS: weakref.WeakValueDictionary[int, Any] = weakref.WeakValueDictionary()
_RICH_MANAGER_STACKVAR: contextvars.ContextVar[tuple[Any, ...]] = contextvars.ContextVar('progiter_rich_manager_stack', default=())


def _get_rich_manager_stack() -> tuple[Any, ...]:
    return _RICH_MANAGER_STACKVAR.get()


def _get_current_rich_manager() -> Any | None:
    """
    Return the current active rich manager for this context.

    Example:
        >>> from progiter.manager import _get_current_rich_manager
        >>> assert _get_current_rich_manager() is None
    """
    for manager in reversed(_get_rich_manager_stack()):
        try:
            if manager.enabled and manager._active:
                return manager
        except ReferenceError:
            ...
    return None


def _push_current_rich_manager(manager: Any) -> None:
    stack = tuple(m for m in _get_rich_manager_stack() if m is not manager)
    _RICH_MANAGER_STACKVAR.set(stack + (manager,))


def _pop_current_rich_manager(manager: Any) -> None:
    stack = tuple(m for m in _get_rich_manager_stack() if m is not manager)
    _RICH_MANAGER_STACKVAR.set(stack)


def _normalize_progkw(default_progkw: dict[str, Any], verbose: Any, kw: dict[str, Any]) -> dict[str, Any]:
    """
    Merge manager defaults with per-progress keyword arguments.

    Example:
        >>> from progiter.manager import _normalize_progkw
        >>> result = _normalize_progkw({'verbose': 2, 'freq': 10}, 'auto', {'freq': 3})
        >>> assert result['verbose'] == 2
        >>> assert result['freq'] == 3
        >>> result = _normalize_progkw({'verbose': 2}, 0, {})
        >>> assert result['verbose'] == 0
    """
    progkw = default_progkw.copy()
    progkw.update(kw)
    if verbose != 'auto':
        progkw['verbose'] = verbose
    else:
        progkw.setdefault('verbose', None)
    return progkw


def _choose_auto_backend(auto_policy: str = 'auto', stream: Any = None, enabled: bool = True) -> str:
    """
    Choose a backend for ``backend='auto'``.

    Example:
        >>> from progiter.manager import _choose_auto_backend
        >>> assert _choose_auto_backend(enabled=False) == 'none'
        >>> assert _choose_auto_backend(auto_policy='progiter') == 'progiter'
        >>> assert _choose_auto_backend(auto_policy='tty', stream=object()) == 'progiter'
    """
    auto_policy = _coerce_choice(auto_policy, {'auto', 'rich', 'progiter', 'tty', 'notebook'}, 'auto_policy')
    if not enabled:
        return 'none'
    if PROGITER_NOTHREAD:
        return 'progiter'
    if auto_policy == 'progiter':
        return 'progiter'
    rich_available = _rich_is_available()
    if auto_policy == 'rich':
        return 'rich' if rich_available else 'progiter'
    if auto_policy == 'tty':
        return 'rich' if rich_available and _stream_is_tty(stream) else 'progiter'
    if auto_policy == 'notebook':
        return 'rich' if rich_available and _detect_notebook() else 'progiter'
    return 'rich' if rich_available else 'progiter'


class ManagedProgIter(ProgIter[_T]):
    """A ProgIter with manager ownership and presentation options."""

    _kernel_compatible = True

    def __init__(self, *args: Any, manager: Any = None,
                 transient: bool = False, spinner: bool = False,
                 unknown_total_policy: str = 'complete',
                 refresh_policy: str = 'auto', **kwargs: Any) -> None:
        self.transient = transient
        self.spinner = spinner
        self.unknown_total_policy = _coerce_choice(
            unknown_total_policy, {'complete', 'keep'}, 'unknown_total_policy')
        self.refresh_policy = _coerce_choice(
            'throttle' if refresh_policy == 'auto' else refresh_policy,
            {'throttle', 'eager', 'manual'}, 'refresh_policy')
        if kwargs.get('time_thresh', 2.0) is None:
            kwargs['time_thresh'] = 0.0
        if 'mininterval' in kwargs and kwargs['mininterval'] is None:
            kwargs['mininterval'] = 0.0
        super().__init__(*args, **kwargs)
        if self.refresh_policy == 'eager':
            self.adjust = False
            self.freq = self._initial_freq = 1
            self.time_thresh = 0.0
        self.manager = manager
        self.info_text = None
        if manager is not None and self.enabled:
            manager._register_progiter(self)

    def _set_manager(self, manager: Any) -> None:
        self.manager = manager
        if self.enabled:
            manager._register_progiter(self)

    def begin(self: _MP) -> _MP:
        if self.enabled and not self.finished and self.manager is not None:
            self.manager._register_progiter(self)
        super().begin()
        return self

    def _scheduled_display(self) -> None:
        if self.refresh_policy == 'manual':
            self._force_next_display = False
        else:
            super()._scheduled_display()

    def update_info(self, text: Any) -> None:
        if self.enabled and self.mode != 'silent' and text is not None:
            self.info_text = text
            if self.mode == 'jsonl':
                task_id, run_id = self._event_identity()
                write_json_record(self.stream, dict(schema_version=SCHEMA_VERSION,
                                                    event='info', task_id=task_id,
                                                    run_id=run_id, message=str(text)))
                return
            if self._log_policy is not None:
                write_record(self, 'Info: ' + clean_text(text, 240))
                return
            self.ensure_newline()
            self._write(f'+ --- Info --- +\n{text}\n+ ------------ +\n')
            self._tryflush()

    def _finish(self, status: ProgressStatus) -> None:
        if not self.enabled or self.finished:
            return
        try:
            super()._finish(status)
        finally:
            if self.finished:
                try:
                    self._finish_presentation()
                finally:
                    if self.manager is not None:
                        self.manager._deregister_progiter(self)

    def _finish_presentation(self) -> None:
        pass

    def _render_message(self) -> None:
        manager = self.manager
        if manager is not None and self.mode != 'silent':
            for other in manager.prog_iters:
                if other is not self and other.stream is self.stream and other.mode != 'silent':
                    other.ensure_newline()
        super()._render_message()

    def remove(self) -> None:
        """Close a task. Plain output that has been emitted cannot be removed."""
        self.close()


class RichProgIter(ManagedProgIter[_T]):
    """The shared ProgIter engine presented by an optional Rich live display.

    Rich task counts, rates, elapsed time and status are display-only copies of
    engine snapshots. Rich's own speed estimator is not authoritative.
    """

    _kernel_compatible = True

    _always_render_final = True

    def __init__(self, iterable: Iterable[_T] | AsyncIterable[_T] | None = None, desc: str | None = None,
                 total: int | None = None, freq: int = 1, initial: int = 0,
                 eta_window: int | None = 64, clearline: bool = True, adjust: bool = True,
                 time_thresh: float | None = 2.0, show_times: bool = True,
                 show_wall: bool = False, enabled: bool = True,
                 verbose: int | None = None, stream: Any = None,
                 chunksize: int | None = None, rel_adjust_limit: float = 4.0,
                 transient: bool = False, manager: Any = None,
                 spinner: bool = False, unknown_total_policy: str = 'complete',
                 refresh_policy: str = 'auto', _self_managed: bool = False,
                 **kwargs: Any) -> None:
        # Retain the historical positional argument order of this adapter.
        if kwargs.pop('mode', None) not in {None, 'legacy', 'rich'}:
            raise ValueError("Rich tasks do not support mode; choose a plain manager")
        if manager is None:
            manager = _RichProgIterManager(stream=kwargs.get('file', stream))
        self.task_id = None
        self._rich_display = None
        self._rich_total = None
        self._removed = False
        super().__init__(
            iterable=iterable, desc=desc, total=total, freq=freq, initial=initial,
            eta_window=eta_window, clearline=clearline, adjust=adjust,
            time_thresh=time_thresh, show_times=show_times, show_wall=show_wall,
            enabled=enabled, verbose=verbose, stream=stream, chunksize=chunksize,
            rel_adjust_limit=rel_adjust_limit, transient=transient, manager=manager,
            spinner=spinner, unknown_total_policy=unknown_total_policy,
            refresh_policy=refresh_policy, mode='legacy', **kwargs)
        self.mode = 'rich'

    @property
    def _completed(self) -> int:
        # Compatibility with the old private counter; no independent state.
        return self.n

    def _render_message(self) -> None:
        if self._removed:
            return
        snapshot = self._snapshot()
        manager = self.manager
        manager._start_display()
        display = manager.rich_progress
        total = snapshot.total
        if (total is None and snapshot.status == 'completed' and
                self.unknown_total_policy == 'complete'):
            total = snapshot.completed
        extra = self._extra_fn() if self._extra_fn is not None else self.extra
        description = ' '.join(str(v) for v in (snapshot.desc, extra) if v)
        # Rich update(total=None) means keep the previous total. Recreate the
        # presentation row on a known-to-unknown transition using public APIs.
        if self.task_id is not None and (self._rich_display is not display or
                                          (total is None and self._rich_total is not None)):
            # A task ID is valid only with its owning Rich display.
            assert self._rich_display is not None
            self._rich_display.remove_task(self.task_id)
            self.task_id = None
        fields = {'progiter_snapshot': snapshot, 'progiter_chunksize': self.chunksize,
                  'progiter_show_percent': self.show_percent,
                  'progiter_show_rate': self.show_times and self.show_rate,
                  'progiter_show_eta': self.show_times and self.show_eta,
                  'progiter_show_total': self.show_times and self.show_total}
        if self.task_id is None:
            self.task_id = display.add_task(description, total=total,
                                            completed=snapshot.completed, **fields)
            self._rich_display = display
        else:
            display.update(self.task_id, total=total, completed=snapshot.completed,
                           description=description, **fields)
        self._rich_total = total
        if snapshot.status != 'running':
            display.stop_task(self.task_id)

    def _finish_presentation(self) -> None:
        if self.transient:
            self._remove_row()

    def refresh(self, nolock: bool = False) -> None:
        if self.enabled and not self.finished:
            super().refresh(nolock=nolock)
            current = _get_current_rich_manager()
            if current is not None and current.rich_progress is self._rich_display:
                current.live_context.refresh()

    def _remove_row(self) -> None:
        if self.task_id is not None:
            assert self._rich_display is not None
            self._rich_display.remove_task(self.task_id)
            self.task_id = None
        self._removed = True

    def remove(self) -> None:
        self._remove_row()
        self.close()

    def reset(self, total: int | None = None) -> None:
        super().reset(total=total)
        self._remove_row()
        self._removed = False
        self._rich_display = None
        self._rich_total = None

    def update_info(self, text: Any) -> None:
        if self.enabled:
            self.manager.update_info(text)

    def ensure_newline(self) -> None:
        pass

    def _tryflush(self) -> None:
        pass


class BaseProgIterManager:
    def _register_progiter(self, prog: Any) -> None:
        if prog not in self.prog_iters:
            self.prog_iters.append(prog)

    def _deregister_progiter(self, prog: Any) -> None:
        self.prog_iters = [p for p in self.prog_iters if p is not prog and not p.finished]

    def _close_tasks(self, error: BaseException | None = None) -> None:
        first_error = None
        for prog in list(self.prog_iters):
            try:
                if error is None:
                    prog.close()
                else:
                    prog._finish_after_exception(error)
            except BaseException as cleanup_error:
                if first_error is None:
                    first_error = cleanup_error
        if first_error is not None:
            raise first_error

    def new(self, iterable: Iterable[_T] | AsyncIterable[_T] | None = None, total: int | None = None,
            desc: str | None = None, transient: bool = False,
            spinner: bool = False, verbose: int | Literal['auto'] | None = 'auto',
            **kw: Any) -> ManagedProgIter[_T]:
        """Alias for progiter(); create a managed iterable or manual task."""
        return getattr(self, 'progiter')(iterable, total, desc, transient, spinner, verbose, **kw)

    def __call__(self, iterable: Iterable[_T] | AsyncIterable[_T] | None = None, total: int | None = None,
                 desc: str | None = None, transient: bool = False,
                 spinner: bool = False, verbose: int | Literal['auto'] | None = 'auto',
                 **kw: Any) -> ManagedProgIter[_T]:
        """Create a managed task. Prefer the iterable as the only positional argument.

        Fully consumed iterable tasks need no manager scope. Pass total= and
        desc= by keyword, as for ProgIter. Historical positional order is kept.
        """
        return getattr(self, 'progiter')(iterable, total, desc, transient, spinner, verbose, **kw)

    def start(self: _M) -> _M:
        return self

    def begin(self: _M) -> _M:
        return self.start()

    def stop(self, **kwargs: Any) -> Any:
        ...

    def __enter__(self: _M) -> _M:
        depth = getattr(self, '_context_depth', 0)
        if depth == 0:
            self.start()
        self._context_depth = depth + 1
        return self

    def __exit__(self, exc_type: Type[BaseException] | None = None, exc_val: BaseException | None = None, exc_tb: TracebackType | None = None) -> Any:
        depth = getattr(self, '_context_depth', 0)
        self._context_depth = max(0, depth - 1)
        if depth > 1:
            return False
        try:
            self.stop(exc_type=exc_type, exc_val=exc_val, exc_tb=exc_tb)
        except BaseException as cleanup_error:
            if exc_val is None:
                raise
            add_note = getattr(exc_val, 'add_note', None)
            if callable(add_note):
                add_note(f'ProgressManager cleanup failed: {cleanup_error!r}')
        return False




class _RichProgIterManager(BaseProgIterManager):
    """
    rich specific backend.

    Example:
        >>> # xdoctest: +REQUIRES(module:rich)
        >>> # Test verbose = 0
        >>> from progiter.manager import ProgressManager
        >>> import time
        >>> pman = ProgressManager(backend='rich', verbose=0)
        >>> with pman:
        >>>     for i in pman.progiter(range(10), desc='should not show1'):
        >>>         ...
        >>>     for i in pman.progiter(range(10), verbose=1, desc='should show2'):
        >>>         ...
        >>>     for i in pman.progiter(range(10), verbose=0, desc='should not show3'):
        >>>         ...
    """

    prog_iters: list[Any]
    enabled: bool
    info_panel: Any
    rich_progress: Any
    default_progkw: dict[str, Any]
    live_context: Any
    progress_group: Any
    _is_main_manager: Any


    def __init__(self, **kwargs: Any) -> None:
        self.prog_iters = []
        self.enabled = kwargs.pop('enabled', True)
        self.info_panel = None
        self.rich_progress = None
        self.progress_group = None
        self.live_context = None
        self._is_main_manager = None

        self.stream = kwargs.get('file', kwargs.get('stream'))
        self.setup_rich()
        self._active = False
        self._stacked = False
        self._explicit_active = False
        self._stopping = False
        self._needs_new_display = False

        self.default_progkw = dict({
            'verbose': kwargs.pop('verbose', None),
            'unknown_total_policy': kwargs.pop('unknown_total_policy', 'complete'),
            'refresh_policy': kwargs.pop('refresh_policy', 'auto'),
        })
        self.default_progkw.update(kwargs)

    def _deregister_progiter(self, prog: Any) -> None:
        super()._deregister_progiter(prog)
        if (self._active and not self._explicit_active and not self._stopping
                and not any(p.started and not p.finished for p in self.prog_iters)):
            self._stop_display()

    def _ensure_attached(self) -> None:
        if not self._active:
            current = _get_current_rich_manager()
            if (self._needs_new_display or self.rich_progress is None or
                    (current is not None and current.rich_progress is not self.rich_progress) or
                    (current is None and not self._is_main_manager)):
                self.setup_rich()
                self._needs_new_display = False

    def progiter(self, iterable: Iterable[Any] | AsyncIterable[Any] | None = None, total: int | None = None,
                 desc: Any | None = None, transient: bool = False,
                 spinner: bool = False, verbose: Any = 'auto', **kw: Any) -> Any:
        progkw = _normalize_progkw(self.default_progkw, verbose, kw)
        default_total = progkw.pop('total', None)
        default_desc = progkw.pop('desc', None)
        total = default_total if total is None else total
        desc = default_desc if desc is None else desc
        if not self.enabled:
            progkw['enabled'] = False
        return RichProgIter(
            manager=self, iterable=iterable, total=total, desc=desc,
            transient=transient, spinner=spinner, **progkw)

    def setup_rich(self) -> None:
        __import__('rich')
        rich_progress_mod = __import__('rich.progress', fromlist=[''])
        rich_console_mod = __import__('rich.console', fromlist=[''])
        rich_live_mod = __import__('rich.live', fromlist=[''])

        Group = rich_console_mod.Group
        Live = rich_live_mod.Live
        BarColumn = rich_progress_mod.BarColumn
        richProgress = rich_progress_mod.Progress
        ProgressColumnBase: Any = rich_progress_mod.ProgressColumn
        Text = rich_progress_mod.Text

        current = _get_current_rich_manager()
        if current is not None and current is not self:
            self._is_main_manager = False
            self.live_context = None
            self.rich_progress = current.rich_progress
            self.progress_group = current.progress_group
            self.info_panel = current.info_panel
        else:
            self._is_main_manager = True

            class SnapshotColumn(ProgressColumnBase):
                """Display only the authoritative engine sample."""

                def __init__(self, field: str) -> None:
                    super().__init__()
                    self.field = field

                def render(self, task: Any) -> Any:
                    snap = task.fields.get('progiter_snapshot')
                    if snap is None:
                        return Text('')
                    if self.field == 'description':
                        return Text(task.description)
                    if self.field == 'status':
                        return Text(snap.status)
                    if self.field == 'percent' and task.fields['progiter_show_percent']:
                        if snap.total is not None and snap.total > 0:
                            return Text(f'{100 * snap.completed / snap.total:.0f}%')
                        return Text('')
                    if self.field == 'rate' and task.fields['progiter_show_rate']:
                        rate = snap.rate * (task.fields['progiter_chunksize'] or 1)
                        return Text(f'{rate:.2f} Hz' if rate > .001 else f'{rate:g} Hz')
                    if self.field == 'eta' and task.fields['progiter_show_eta']:
                        return Text('eta=' + ('?' if snap.eta is None else str(timedelta(seconds=int(snap.eta)))))
                    if self.field == 'elapsed' and task.fields['progiter_show_total']:
                        return Text('total=' + str(timedelta(seconds=int(snap.elapsed))))
                    return Text('')

            self.rich_progress = richProgress(
                SnapshotColumn('description'),
                BarColumn(),
                SnapshotColumn('percent'),
                rich_progress_mod.MofNCompleteColumn(),
                SnapshotColumn('rate'),
                SnapshotColumn('eta'),
                SnapshotColumn('elapsed'),
                SnapshotColumn('status'),
            )
            self.info_panel = None
            self.progress_group = Group(self.rich_progress)
            console = None if self.stream is None else rich_console_mod.Console(file=self.stream)
            self.live_context = Live(self.progress_group, console=console)

    def update_info(self, text: Any) -> None:
        if self.enabled:
            self._ensure_attached()
            if not self._is_main_manager:
                current = _get_current_rich_manager()
                if current is not None and current is not self:
                    return current.update_info(text)
            Panel = __import__('rich.panel', fromlist=['']).Panel
            if self.info_panel is None:
                self.info_panel = Panel(text)
                self.progress_group.renderables.insert(0, self.info_panel)
            else:
                self.info_panel.renderable = text
        return None

    def _start_display(self) -> None:
        if self.enabled and not self._active:
            self._ensure_attached()
            if self._is_main_manager:
                self.live_context.__enter__()
                _push_current_rich_manager(self)
                self._stacked = True
            self._active = True

    def start(self) -> Any:
        self._explicit_active = True
        self._start_display()
        return self

    def _stop_display(self, **kw: Any) -> Any:
        if not self._active:
            return None
        if not kw:
            kw = {'exc_type': None, 'exc_val': None, 'exc_tb': None}
        try:
            if self._is_main_manager:
                return self.live_context.__exit__(**kw)
        finally:
            if self._stacked:
                _pop_current_rich_manager(self)
                self._stacked = False
            self._active = False
            self._needs_new_display = True

    def stop(self, **kw: Any) -> None:
        self._stopping = True
        try:
            self._close_tasks(kw.get('exc_val'))
        finally:
            try:
                self._stop_display(**kw)
            finally:
                self._explicit_active = False
                self._stopping = False


class _ProgIterManager(BaseProgIterManager):
    """
    progiter specific backend
    """

    enabled: bool
    default_progkw: dict[str, Any]
    prog_iters: list[ManagedProgIter]


    _is_main_manager = False

    def __init__(self, **kwargs: Any) -> None:
        self.enabled = kwargs.get('enabled', True)
        # Default arguments for new progiters
        self.default_progkw = {
            'time_thresh': 2.0,
        }
        self.default_progkw.update(kwargs)
        self.prog_iters = []
        self._active = False

    def progiter(self, iterable: Iterable[Any] | AsyncIterable[Any] | None = None, total: int | None = None,
                 desc: Any | None = None, transient: bool = False,
                 spinner: bool = False, verbose: Any = 'auto', **kw: Any) -> Any:
        progkw = _normalize_progkw(self.default_progkw, verbose, kw)
        default_total = progkw.pop('total', None)
        default_desc = progkw.pop('desc', None)
        total = default_total if total is None else total
        desc = default_desc if desc is None else desc
        prog = ManagedProgIter(iterable, total=total, desc=desc, transient=transient,
                               spinner=spinner, **progkw)
        if prog.enabled and prog.mode != 'silent':
            for other in self.prog_iters:
                if other.stream is prog.stream and other.mode != 'silent':
                    other.ensure_newline()
                    other.clearline = False
        prog._set_manager(self)
        return prog

    def stop(self, **kw: Any) -> None:
        self._close_tasks(kw.get('exc_val'))

    def update_info(self, text: Any) -> None:
        if self.enabled:
            self.prog_iters = [p for p in self.prog_iters if not p.finished]
            visible = [p for p in self.prog_iters if p.mode != 'silent']
            if not visible:
                stream = self.default_progkw.get('file', self.default_progkw.get('stream'))
                actual_stream = sys.stdout if stream is None else stream
                mode = resolve_mode(requested_mode(self.default_progkw.get('mode')), actual_stream)
                if mode == 'silent':
                    return None
                if mode == 'jsonl':
                    write_json_record(actual_stream, dict(schema_version=SCHEMA_VERSION,
                                                          event='info', task_id=None,
                                                          run_id=None, message=str(text)))
                elif mode == 'log':
                    actual_stream.write(encode_record(actual_stream, 'Info: ' + clean_text(text, 240)))
                    try:
                        actual_stream.flush()
                    except IOError:
                        pass
                else:
                    print(f'+ --- Info --- +\n{text}\n+ ------------ +', file=stream)
            else:
                visible[0].update_info(text)
        return None


class ProgressManager(BaseProgIterManager):
    r"""
    A progress manager.

    Manage multiple progress bars, either with rich or ProgIter.

    ``mode='log'`` selects the plain backend with append-only records;
    ``mode='auto'`` selects terminal or log presentation per task's stream.
    ``mode='rich'`` selects optional Rich; ``mode='silent'`` measures
    without output. An explicit compatible backend selector is still accepted. With no
    mode, backend or auto_policy and no PROGITER_MODE setting, use plain auto
    presentation. Explicit legacy backend selectors retain their old policy. Additional keyword arguments become
    task defaults (e.g. min_interval=10, max_interval=60 for log mode).

    CommandLine:
        xdoctest -m progiter.manager ProgressManager:0
        xdoctest -m progiter.manager ProgressManager:1
        xdoctest -m progiter.manager ProgressManager:2

    Example:
        >>> from progiter.manager import ProgressManager
        >>> from progiter import progiter
        >>> # Can use plain progiter or rich
        >>> # The usecase for plain progiter is when threads / live output
        >>> # is not desirable and you just want plain stdout progress
        >>> pman = ProgressManager(backend='progiter')
        >>> with pman:
        >>>     oprog = pman.progiter(range(20), desc='outer loop', verbose=3)
        >>>     for i in oprog:
        >>>         oprog.set_postfix(f'Doing step {i}', refresh=False)
        >>>         for i in pman.progiter(range(100), desc=f'inner loop {i}'):
        >>>             pass
        >>> #
        >>> # xdoctest: +REQUIRES(module:rich)
        >>> self = pman = ProgressManager(backend='rich')
        >>> pman = ProgressManager(backend='rich')
        >>> with pman:
        >>>     oprog = pman.progiter(range(20), desc='outer loop', verbose=3)
        >>>     for i in oprog:
        >>>         oprog.set_postfix(f'Doing step {i}', refresh=False)
        >>>         for i in pman.progiter(range(100), desc=f'inner loop {i}'):
        >>>             pass

    Example:
        >>> # A fairly complex example
        >>> # xdoctest: +REQUIRES(module:rich)
        >>> from progiter.manager import ProgressManager
        >>> import time
        >>> delay = 0.00005
        >>> N_inner = 300
        >>> N_outer = 11
        >>> self = pman = ProgressManager(backend='rich')
        >>> with pman:
        >>>     oprog = pman(range(N_outer), desc='outer loop')
        >>>     for i in oprog:
        >>>         if i > 7:
        >>>             self.update_info(f'The info panel gives detailed updates\nWe are now at step {i}\nWe are just about done now')
        >>>         elif i > 5:
        >>>             self.update_info(f'The info panel gives detailed updates\nWe are now at step {i}')
        >>>         oprog.set_postfix(f'Doing step {i}')
        >>>         N = 1000
        >>>         for j in pman(iter(range(N_inner)), total=None if i % 2 == 0 else N_inner, desc=f'inner loop {i}', transient=i < 4):
        >>>             time.sleep(delay)

    Example:
        >>> # Test complex example over a grid of parameters
        >>> # xdoctest: +REQUIRES(module:ubelt)
        >>> # xdoctest: +REQUIRES(module:rich)
        >>> import ubelt as ub
        >>> from progiter.manager import ProgressManager, ManagedProgIter
        >>> import time
        >>> delay = 0.000005
        >>> N_inner = 300
        >>> N_outer = 11
        >>> basis = {
        >>>     'with_info': [0, 1],
        >>>     'backend': ['progiter', 'rich'],
        >>>     'enabled': [0, 1],
        >>>     #'with_info': [1],
        >>> }
        >>> grid = list(ub.named_product(basis))
        >>> grid_prog = ManagedProgIter(grid, desc='Test cases over grid', verbose=3)
        >>> grid_prog.update_info('Here we go')
        >>> for item in grid:
        >>>     grid_prog.ensure_newline()
        >>>     grid_prog.update_info(f'Running grid test {ub.urepr(item, nl=1)}')
        >>>     print('\n\n')
        >>>     self = ProgressManager(backend=item['backend'], enabled=item['enabled'])
        >>>     with self:
        >>>         outer_prog = self.progiter(range(N_outer), desc='outer loop')
        >>>         for i in outer_prog:
        >>>             if item['with_info']:
        >>>                 if i > 7:
        >>>                     outer_prog.update_info(f'The info panel gives detailed updates\nWe are now at step {i}\nWe are just about done now')
        >>>                 elif i > 5:
        >>>                     outer_prog.update_info(f'The info panel gives detailed updates\nWe are now at step {i}')
        >>>             outer_prog.set_postfix(f'Doing step {i}')
        >>>             inner_kwargs = dict(
        >>>                 total=None if i % 2 == 0 else N_inner,
        >>>                 transient=i < 4,
        >>>                 time_thresh=delay * 2.3,
        >>>                 desc=f'inner loop {i}',
        >>>             )
        >>>             for j in self.progiter(iter(range(N_inner)), **inner_kwargs):
        >>>                 time.sleep(delay)
        >>>     grid_prog.update_info(f'Finished test item')

    Example:
        >>> # Demo manual usage
        >>> # xdoctest: +REQUIRES(module:rich)
        >>> from progiter.manager import ProgressManager
        >>> from progiter import manager
        >>> import time
        >>> pman = ProgressManager()
        >>> pman.start()
        >>> task1 = pman.progiter(desc='task1', total=100)
        >>> task2 = pman.progiter(desc='task2')
        >>> for i in range(100):
        >>>     task1.update()
        >>>     task2.update(2)
        >>>     time.sleep(0.001)
        >>> ProgressManager.stopall()

    Example:
        >>> # Demo manual usage (progiter backend)
        >>> from progiter.manager import ProgressManager
        >>> from progiter import manager
        >>> import time
        >>> pman = ProgressManager(backend='progiter', adjust=0, freq=1)
        >>> pman.start()
        >>> task1 = pman.progiter(desc='task1', total=12)
        >>> task2 = pman.progiter(desc='task2')
        >>> task1.update()
        >>> task2.update()
        >>> for i in range(10):
        >>>     time.sleep(0.001)
        >>>     task1.update()
        >>>     time.sleep(0.001)
        >>>     task2.update(2)
        >>> ProgressManager.stopall()

    Example:
        >>> # backend='auto' is where fallback and display policy live.
        >>> from progiter.manager import ProgressManager
        >>> pman = ProgressManager(backend='auto', auto_policy='progiter')
        >>> assert pman.backend_key == 'progiter'
        >>> pman = ProgressManager(backend='auto', enabled=False)
        >>> assert pman.backend_key == 'none'
        >>> assert list(pman.progiter(range(3))) == [0, 1, 2]

    Example:
        >>> # xdoctest: +REQUIRES(module:rich)
        >>> from progiter.manager import ProgressManager
        >>> pman = ProgressManager(backend='rich', unknown_total_policy='keep')
        >>> assert pman.backend_key == 'rich'
        >>> prog = pman.progiter(iter(range(2)), total=None, verbose=0)
        >>> assert prog.unknown_total_policy == 'keep'

    """

    backend: Any
    backend_key: str
    requested_backend: str
    auto_policy: str


    def __init__(self, backend: str | None = None, *, mode: str | None = None,
                 **kwargs: Any) -> None:
        """Choose auto, progiter, rich, or none; other options are task defaults.

        Prefer mode='auto', 'terminal', 'log', 'jsonl', 'legacy', 'silent',
        or 'rich'. Silent measures without output; enabled=False disables
        measurement. backend and measure retain their legacy meaning.
        Omit backend for plain stream-aware auto presentation. Explicit backend
        or auto_policy retains the historical selection when mode is omitted.
        auto_policy controls legacy automatic selection (auto, rich, progiter, tty, notebook). Rich is optional.
        """
        LIVE_PROGRESS_MANAGERS[id(self)] = self
        # Distinguish an omitted selector from deliberate legacy API use.
        legacy_selection = backend is not None or 'auto_policy' in kwargs
        backend = 'auto' if backend is None else backend
        auto_policy = kwargs.pop('auto_policy', 'auto')
        enabled = kwargs.get('enabled', True) and not globally_disabled()
        if not enabled:
            kwargs['enabled'] = False
        stream = kwargs.get('file', kwargs.get('stream'))
        requested_backend = backend
        # A single selector for new code, with historical backend selection
        # retained when no mode is supplied. Explicit legacy backends take
        # precedence over the environment for incompatible presentation modes.
        explicit_mode = mode
        mode = (requested_mode(explicit_mode) if backend in {'auto', 'progiter'}
                or explicit_mode is not None else None)
        if mode is None and backend in {'auto', 'progiter'} and not legacy_selection:
            mode = 'auto'
        if mode == 'rich':
            if backend not in {'auto', 'rich'}:
                if backend == 'progiter' and explicit_mode is None:
                    kwargs['mode'] = 'legacy'
                else:
                    raise ValueError("mode='rich' conflicts with the requested backend")
            else:
                backend = 'rich'
                kwargs.pop('mode', None)
        elif mode == 'silent' and backend in {'auto', 'none'}:
            if 'measure' in kwargs and not kwargs['measure']:
                raise ValueError("mode='silent' requires measurement; use enabled=False to disable")
            backend = 'none'
            kwargs['measure'] = True
            kwargs.pop('mode', None)
        elif backend in {'auto', 'progiter'}:
            if mode is not None:
                kwargs['mode'] = mode
                backend = 'progiter'
        elif mode is not None:
            raise ValueError("mode conflicts with the requested Rich or none backend")

        # Only deliberate legacy selection reaches automatic Rich discovery.
        if backend == 'auto':
            backend = _choose_auto_backend(
                auto_policy=auto_policy, stream=stream, enabled=enabled)
        else:
            backend = _coerce_choice(backend, {'rich', 'progiter', 'none'}, 'backend')

        if not enabled:
            backend = 'none'
        if 'measure' in kwargs and backend != 'none':
            raise ValueError("measure is only supported with backend='none'")
        if backend == 'none':
            kwargs.pop('mode', None)
            self.backend = _NullProgIterManager(**kwargs)
        elif backend == 'rich':
            self.backend = _RichProgIterManager(**kwargs)
        elif backend == 'progiter':
            # A legacy backend fallback historically used the legacy renderer.
            kwargs.setdefault('mode', 'legacy')
            self.backend = _ProgIterManager(**kwargs)
        else:
            raise KeyError(backend)

        self.backend_key = backend
        self.requested_backend = requested_backend
        self.auto_policy = auto_policy

    def progiter(self, iterable: Iterable[_T] | AsyncIterable[_T] | None = None, total: int | None = None,
                 desc: str | None = None, transient: bool = False,
                 spinner: bool = False, verbose: int | Literal['auto'] | None = 'auto',
                 **kw: Any) -> ManagedProgIter[_T]:
        """Create a task with the same core API as ProgIter.

        Pass iterable for count-at-yield iteration, or total for manual updates.
        Other ProgIter options are accepted in kw and override manager defaults.
        transient and spinner are Rich presentation options. verbose='auto'
        inherits the manager setting. The returned task supports update(),
        close(), reset(), status, n, and context management in every backend.
        """
        return self.backend.progiter(iterable, total, desc, transient, spinner, verbose, **kw)

    def map(self, function: Callable[[_T], _R], iterable: Iterable[_T], *,
            executor: str | Executor = 'thread', max_workers: int | None = None,
            max_pending: int = 32, ordered: bool = True,
            poll_interval: float | None = 1.0,
            **progress_kw: Any) -> Iterator[_R]:
        """Compatibility API: run work in an executor and count observed results.

        New code should compose ProgIter with standard Python iterators, or
        use progiter.concurrent.ProgressMapper for bounded parallel mapping.
        This method retains the historical single-source fail-on-observation
        contract; the configured mapper has input-ordered exception delivery.

        Results are ordered by input unless ordered=False. At most max_pending
        submitted results are unconsumed (including buffered completions).
        Failures propagate when observed. Iteration owns internally created
        pools; close a partially consumed iterator to cancel queued work and
        join its pool. A supplied Executor is borrowed, never shut down.
        Only the consuming thread updates progress. poll_interval gives it
        observation opportunities while waiting for workers (None disables
        polling); the renderer still controls emissions. Owned process pools
        use spawn. Other keywords configure the manual progress task
        (desc, total, parent, etc.).
        """
        from progiter._executor import executor_map
        return executor_map(self, function, iterable, executor=executor,
                            max_workers=max_workers, max_pending=max_pending,
                            ordered=ordered, poll_interval=poll_interval, **progress_kw)

    async def __aenter__(self) -> ProgressManager:
        """Async scope; no implicit background task or thread is started."""
        return self.__enter__()

    async def __aexit__(self, exc_type: Type[BaseException] | None,
                        exc_val: BaseException | None,
                        exc_tb: TracebackType | None) -> Any:
        return self.__exit__(exc_type, exc_val, exc_tb)

    def write(self, message: Any) -> None:
        """Write an informational message using the manager's output policy.

        Call on the same owner as progress updates. JSONL writes an info
        record; log mode writes a sanitized line; Rich uses its live console.
        This is not a general interception of print() or logging handlers.
        Disabled/silent managers suppress the message.
        """
        backend = self.backend
        if not backend.enabled:
            return
        if self.backend_key == 'rich':
            backend._ensure_attached()
            current = _get_current_rich_manager()
            owner = backend if backend._is_main_manager else current
            if owner is None:
                raise RuntimeError('Rich display has no active owner')
            owner.live_context.console.print(str(message), markup=False, highlight=False)
            return
        defaults = backend.default_progkw
        stream = defaults.get('file', defaults.get('stream'))
        if stream is None:
            stream = sys.stdout
        mode = resolve_mode(requested_mode(defaults.get('mode')), stream)
        # A per-task mode can override the manager default. Do not inject
        # arbitrary text into an active structured stream.
        tasks = [p for p in backend.prog_iters if p.stream is stream and not p.finished]
        modes = {p.mode for p in tasks}
        if mode == 'silent':
            return
        modes.discard('silent')
        if 'jsonl' in modes or mode == 'jsonl':
            if modes - {'jsonl'}:
                raise ValueError('Cannot write to a mixed JSONL and text progress stream')
            write_json_record(stream, dict(schema_version=SCHEMA_VERSION, event='info',
                                           task_id=None, run_id=None, message=str(message)))
        elif mode == 'log' or 'log' in modes:
            for task in tasks:
                task.ensure_newline()
            stream.write(encode_record(stream, 'Info: ' + clean_text(message, 240)))
        else:
            for task in tasks:
                task.ensure_newline()
            stream.write(str(message) + '\n')
        try:
            stream.flush()
        except IOError:
            pass

    def update_info(self, text: Any) -> None:
        return self.backend.update_info(text)

    def start(self: _PM) -> _PM:
        self.backend.start()
        return self

    def stop(self, *args: Any, **kwargs: Any) -> Any:
        return self.backend.stop(*args, **kwargs)

    @property
    def _is_main_manager(self) -> bool:
        return bool(getattr(self.backend, '_is_main_manager', False))

    @classmethod
    def stopall(cls, backend: str | None = None, raise_errors: bool = False) -> list[Exception]:
        """
        Stop all live progress managers.

        Args:
            backend (str | None): If specified, only stop managers whose
                resolved backend matches this value.
            raise_errors (bool): If True, re-raise the first cleanup error.

        Returns:
            list[Exception]: cleanup errors, if any.

        Example:
            >>> from progiter import manager
            >>> errors = manager.ProgressManager.stopall()
            >>> assert isinstance(errors, list)
        """
        errors: list[Exception] = []
        for pman in reversed(list(LIVE_PROGRESS_MANAGERS.values())):
            if backend is not None and getattr(pman, 'backend_key', None) != backend:
                continue
            try:
                pman.stop()
            except Exception as ex:
                errors.append(ex)
                if raise_errors:
                    raise
        return errors


class _NullProgIterManager(BaseProgIterManager):
    """No-output backend; disabled by default, optionally measures silently."""

    enabled = False
    _is_main_manager = False

    def __init__(self, **kwargs: Any) -> None:
        self.measure = bool(kwargs.pop('measure', False)) and kwargs.get('enabled', True)
        self.default_progkw = kwargs.copy()
        self.prog_iters = []
        self._active = False

    def progiter(self, iterable: Iterable[Any] | AsyncIterable[Any] | None = None, total: int | None = None,
                 desc: Any | None = None, transient: bool = False,
                 spinner: bool = False, verbose: Any = 'auto', **kw: Any) -> Any:
        progkw = _normalize_progkw(self.default_progkw, verbose, kw)
        default_total = progkw.pop('total', None)
        default_desc = progkw.pop('desc', None)
        total = default_total if total is None else total
        desc = default_desc if desc is None else desc
        progkw['enabled'] = self.measure and progkw.get('enabled', True)
        return _NullProgIter(
            iterable=iterable, total=total, desc=desc, transient=transient,
            spinner=spinner, manager=self, **progkw)

    def update_info(self, text: Any) -> None:
        pass

    def stop(self, **kw: Any) -> None:
        self._close_tasks(kw.get('exc_val'))


class _NullProgIter(ManagedProgIter[_T]):
    """A shared engine with no output; disabled iteration is a pass-through."""

    _kernel_compatible = True

    def __init__(self, *args: Any, enabled: bool = False, **kwargs: Any) -> None:
        # Silent measurement has no renderer regardless of environment.
        kwargs.pop('mode', None)
        super().__init__(*args, enabled=enabled, mode='silent', **kwargs)

    def _render_message(self) -> None:
        self._update_eta()

    def _tryflush(self) -> None:
        pass

    def ensure_newline(self) -> None:
        pass

    def update_info(self, text: Any) -> None:
        pass
