"""
A Progress Iterator

ProgIter lets you measure and print the progress of an iterative process. This
can be done either via an iterable interface or using the manual API. Using the
iterable interface is most common.

The basic usage of ProgIter is simple and intuitive. Just wrap a python
iterable.  The following example wraps a ``range`` iterable and prints reported
progress to stdout as the iterable is consumed.

Example:
    >>> for n in ProgIter(range(1000)):
    >>>     # do some work
    >>>     pass

Note that by default ProgIter reports information about iteration-rate,
fraction-complete, estimated time remaining, time taken so far, and the current
wall time.

Example:
    >>> # xdoctest: +IGNORE_WANT
    >>> def is_prime(n):
    ...     return n >= 2 and not any(n % i == 0 for i in range(2, n))
    >>> for n in ProgIter(range(1000), verbose=1):
    >>>     # do some work
    >>>     is_prime(n)
    1000/1000... rate=114326.51 Hz, eta=0:00:00, total=0:00:00


For more complex applications is may sometimes be desirable to
manually use the ProgIter API. This is done as follows:

Example:
    >>> # xdoctest: +IGNORE_WANT
    >>> n = 3
    >>> prog = ProgIter(desc='manual', total=n, verbose=3)
    >>> prog.begin() # Manually begin progress iteration
    >>> for _ in range(n):
    ...     prog.step(inc=1)  # specify the number of steps to increment
    >>> prog.end()  # Manually end progress iteration
    manual 0/3... rate=0 Hz, eta=?, total=0:00:00
    manual 1/3... rate=14454.63 Hz, eta=0:00:00, total=0:00:00
    manual 2/3... rate=17485.42 Hz, eta=0:00:00, total=0:00:00
    manual 3/3... rate=21689.78 Hz, eta=0:00:00, total=0:00:00


When working with ProgIter in either iterable or manual mode you can use the
``prog.ensure_newline`` method to guarantee that the next call you make to
stdout will start on a new line. You can also use the ``prog.set_extra`` method
to update a dynamci "extra" message that is shown in the formatted output. The
following example demonstrates this.

Example:
    >>> # xdoctest: +IGNORE_WANT
    >>> def is_prime(n):
    ...     return n >= 2 and not any(n % i == 0 for i in range(2, n))
    >>> _iter = range(1000)
    >>> prog = ProgIter(_iter, desc='check primes', verbose=2, show_wall=True)
    >>> for n in prog:
    >>>     if n == 97:
    >>>         print('!!! Special print at n=97 !!!')
    >>>     if is_prime(n):
    >>>         prog.set_extra('Biggest prime so far: {}'.format(n))
    >>>         prog.ensure_newline()
    check primes    0/1000... rate=0 Hz, eta=?, total=0:00:00, wall=2020-10-23 17:27 EST
    check primes    1/1000... rate=95547.49 Hz, eta=0:00:00, total=0:00:00, wall=2020-10-23 17:27 EST
    check primes    4/1000...Biggest prime so far: 3 rate=41062.28 Hz, eta=0:00:00, total=0:00:00, wall=2020-10-23 17:27 EST
    check primes   16/1000...Biggest prime so far: 13 rate=85340.61 Hz, eta=0:00:00, total=0:00:00, wall=2020-10-23 17:27 EST
    check primes   64/1000...Biggest prime so far: 61 rate=164739.98 Hz, eta=0:00:00, total=0:00:00, wall=2020-10-23 17:27 EST
    !!! Special print at n=97 !!!
    check primes  256/1000...Biggest prime so far: 251 rate=206287.91 Hz, eta=0:00:00, total=0:00:00, wall=2020-10-23 17:27 EST
    check primes  512/1000...Biggest prime so far: 509 rate=165271.92 Hz, eta=0:00:00, total=0:00:00, wall=2020-10-23 17:27 EST
    check primes  768/1000...Biggest prime so far: 761 rate=136480.12 Hz, eta=0:00:00, total=0:00:00, wall=2020-10-23 17:27 EST
    check primes 1000/1000...Biggest prime so far: 997 rate=115214.95 Hz, eta=0:00:00, total=0:00:00, wall=2020-10-23 17:27 EST
"""
from __future__ import annotations

import sys
import time
import collections
from itertools import islice
from types import TracebackType
from typing import Any, Callable, Generic, Iterable, Iterator, Literal, Mapping, NamedTuple, Type, TypeVar, cast

from progiter._log import LogPolicy, globally_disabled, requested_mode, resolve_mode


__all__ = [
    'ProgIter',
]

_T = TypeVar('_T')
_P = TypeVar('_P', bound='ProgIter[Any]')

default_timer: Callable[[], float] = time.perf_counter

# A measurment takes place at a given iteration and posixtime.
Measurement = collections.namedtuple('Measurement', ['idx', 'time'])
ProgressStatus = Literal['created', 'running', 'completed', 'closed', 'cancelled', 'failed']


class _ProgressSnapshot(NamedTuple):
    """Immutable sampled state; presentation never owns these measurements.

    Counts reflect the current engine count; time and rate reflect the most
    recent observation. Creating a snapshot does not sample the clock or run
    user-supplied extra callbacks. The public snapshot API belongs to M5.
    """

    desc: str
    status: ProgressStatus
    completed: int
    total: int | None
    initial: int
    elapsed: float
    rate: float
    eta: float | None


CLEAR_BEFORE = '\r'
AT_END = '\n'


def _infer_length(iterable: Any) -> int | None:
    """
    Try and infer the length using the PEP 424 length hint if available.

    adapted from click implementation

    Args:
        iterable (Iterable):

    Returns:
        int | None
    """
    try:
        return len(iterable)
    except (AttributeError, TypeError):  # nocover
        try:
            get_hint = type(iterable).__length_hint__
        except AttributeError:
            return None
        try:
            hint = get_hint(iterable)
        except TypeError:
            return None
        if (hint is NotImplemented or
             not isinstance(hint, int) or
             hint < 0):
            return None
        return hint


class _TQDMCompat(object):
    """
    Base class for ProgIter that implements a restricted TQDM Compatibility API
    """

    desc: str | None


    @classmethod
    def write(cls, s: str, file: Any | None = None, end: str = '\n', nolock: bool = False) -> None:
        """
        simply writes to stdout

        Args:
            s (str): string
            file (None | SupportsWrite):
            end (str): end of line
            nolock (bool):
        """
        fp = file if file is not None else sys.stdout
        fp.write(s)
        fp.write(end)

    def set_description(self: Any, desc: str | None = None, refresh: bool = True) -> None:
        """
        tqdm api compatibility. Changes the description of progress

        Args:
            desc (str | None): description
        """
        self.desc = desc
        if refresh:
            self.refresh()

    def set_description_str(self: Any, desc: str | None = None, refresh: bool = True) -> None:
        """
        tqdm api compatibility. Changes the description of progress

        Args:
            desc (str | None): description string
        """
        self.set_description(desc, refresh)

    def update(self: Any, n: int = 1) -> None:
        """Add n units of reported work, starting lazily if necessary.

        update(0) observes time without incrementing the count. Returns None.
        Do not update once per item of an already wrapped iterable unless an
        additional increment is intended.
        """
        self.step(n)

    def close(self: Any) -> None:
        """Finish the observed run (idempotent); does not imply success."""
        self.end()

    def unpause(self) -> None:
        """ tqdm api compatibility. does nothing """
        pass

    def moveto(self, n: Any) -> None:
        """ tqdm api compatibility. does nothing """
        pass

    def clear(self, nolock: bool = False) -> None:
        """ tqdm api compatibility. does nothing """
        pass

    def refresh(self: Any, nolock: bool = False) -> None:
        """
        tqdm api compatibility. redisplays message
        (can cause a message to print twice)
        """
        if not self.enabled or self.finished:
            return
        if not self.started:
            self.begin()
        else:
            self.display_message()

    @property
    def pos(self) -> int:
        """
        Returns:
            int
        """
        return 0

    @classmethod
    def set_lock(cls, lock: Any) -> None:
        """ tqdm api compatibility. does nothing """
        pass

    @classmethod
    def get_lock(cls) -> None:
        """ tqdm api compatibility. does nothing """
        pass

    def set_postfix_dict(self: Any, ordered_dict: Mapping[str, Any] | Iterable[tuple[str, Any]] | None = None, refresh: bool = True, **kwargs: Any) -> None:
        """
        tqdm api compatibility. calls set_extra

        Args:
            ordered_dict (None | dict):
            refresh (bool):
            **kwargs:
        """
        # Sort in alphabetical order to be more deterministic
        postfix = collections.OrderedDict(
            [] if ordered_dict is None else ordered_dict)
        for key in sorted(kwargs.keys()):
            postfix[key] = kwargs[key]
        # Preprocess stats according to datatype
        for key in postfix.keys():
            import numbers
            # Number: limit the length of the string
            if isinstance(postfix[key], numbers.Number):
                postfix[key] = '{0:2.3g}'.format(postfix[key])
            # Else for any other type, try to get the string conversion
            elif not isinstance(postfix[key], str):
                postfix[key] = str(postfix[key])
            # Else if it's a string, don't need to preprocess anything
        # Stitch together to get the final postfix
        postfix_text = ', '.join(key + '=' + postfix[key].strip()
                                 for key in postfix.keys())
        self.set_postfix_str(postfix_text, refresh=refresh)

    def set_postfix(self: Any, postfix: str | Mapping[str, Any] | Iterable[tuple[str, Any]] | None = None,
                    *, refresh: bool = True, **kwargs: Any) -> None:
        """Show extra text or named metrics, e.g. set_postfix(errors=2).

        Use refresh=False for frequent updates; the next scheduled display
        shows the latest values. An explicit refresh bypasses log throttling.
        Pass either a text string or a mapping of named metrics.
        """
        if isinstance(postfix, str):
            self.set_postfix_str(postfix, refresh=refresh, **kwargs)
        else:
            self.set_postfix_dict(ordered_dict=postfix, refresh=refresh, **kwargs)

    def set_postfix_str(self: Any, s: str = '', refresh: bool = True) -> None:
        """ tqdm api compatibility. calls set_extra """
        self.set_extra(str(s))
        if refresh:
            self.refresh()

    def reset(self: Any, total: int | None = None) -> None:
        """
        Prepare a new run at the configured initial count.

        Retain the current total unless a new total is supplied. Reset does
        not rewind a consumed source iterator. An active iterator must first
        be exhausted or closed.
        """
        if self._iteration_active:
            raise RuntimeError('Close or exhaust the active iterator before reset()')
        if self.started and not self.finished:
            self._finish('closed')
        if total is not None:
            self.total = total
        self.freq = self._initial_freq
        self.started = False
        self.finished = False
        self._status = 'created'
        self._run_uses_iterable = False
        self._source_exhausted = False
        self._likely_homogeneous = None
        self._cursor_at_newline = True
        self._prev_msg_len = 0
        self._reset_internals()

    @property
    def disable(self: Any) -> bool:
        return not self.enabled

    @property
    def n(self: Any) -> int:
        """
        Alias for `self._iter_idx`
        """
        return self._iter_idx

    @n.setter
    def n(self: Any, value: int) -> None:
        """
        TQDM allows the user to set 'n' to control number of iterations
        """
        self._iter_idx = value


class _BackwardsCompat(object):
    """
    Base class for ProgIter that maintains backwards compatibility with older
    versions of the ProgIter API.
    """

    # Backwards Compatibility API
    @property
    def length(self: Any) -> int | None:
        """ alias of total """
        return self.total

    @property
    def label(self: Any) -> str | None:
        """ alias of desc """
        return self.desc

    def start(self: Any) -> ProgIter[Any]:  # nocover
        """
        Alias of :func:`ProgIter.begin`
        """
        return self.begin()

    def stop(self: Any) -> None:  # nocover
        """
        Alias of :func:`ProgIter.end`
        """
        return self.end()


class ProgIter(_TQDMCompat, _BackwardsCompat, Generic[_T]):
    """Measure and report synchronous iteration or manually counted work.

    Wrap an iterable with ``ProgIter(items, desc='Processing')``. To count
    confirmed work, use ``with ProgIter(total=n) as prog`` and call
    ``prog.update()`` after each successful operation. A context manager
    records early exit and caller exceptions; a bare iterator counts items
    yielded, not items successfully processed by its caller.

    Use ``mode='log'`` for sparse append-only output (including under a PTY),
    ``mode='auto'`` for stream-based selection, or omit mode for historical
    output. ``enabled=False`` disables both output and measurement.
    See ``python -m progiter --examples`` for the compact installed guide.

    The core is synchronous: no background refresh or thread-safety guarantee.

    SeeAlso:
        tqdm - https://pypi.python.org/pypi/tqdm

    References:
        .. [DatagenProgBars] http://datagenetics.com/blog/february12017/index.html

    Example:
        >>> # doctest: +SKIP
        >>> def is_prime(n):
        ...     return n >= 2 and not any(n % i == 0 for i in range(2, n))
        >>> for n in ProgIter(range(100), verbose=1, show_wall=True):
        >>>     # do some work
        >>>     is_prime(n)
        100/100... rate=... Hz, total=..., wall=...
    """

    stream: Any
    iterable: Any
    desc: str | None
    total: int | None
    freq: int
    initial: int
    enabled: bool
    adjust: bool
    show_percent: bool
    show_times: bool
    show_rate: bool
    show_eta: bool
    show_total: bool
    show_wall: bool
    eta_window: int | None
    time_thresh: float
    clearline: bool
    chunksize: int | None
    rel_adjust_limit: float
    extra: Any
    started: bool
    finished: bool
    homogeneous: bool | str

    def __init__(self, iterable: Iterable[_T] | None = None, desc: str | None = None,
                 total: int | None = None, freq: int = 1, initial: int = 0,
                 eta_window: int | None = 64, clearline: bool = True,
                 adjust: bool = True, time_thresh: float = 2.0,
                 show_percent: bool = True, show_times: bool = True,
                 show_rate: bool = True, show_eta: bool = True,
                 show_total: bool = True, show_wall: bool = False,
                 enabled: bool = True, verbose: int | None = None,
                 stream: Any | None = None, chunksize: int | None = None,
                 rel_adjust_limit: float = 4.0, homogeneous: bool | str = 'auto',
                 timer: Callable[[], float] | None = None, *, mode: str | None = None,
                 min_interval: float | None = None, max_interval: float | None = None,
                 **kwargs: Any) -> None:
        """
        Configure a progress run. See the installed guide for common patterns.

        Args:
            iterable (List | Iterable):
                A list or iterable to loop over

            desc (str | None):
                description label to show with progress

            total (int | None):
                Maximum length of the process. If not specified, we estimate it
                from the iterable, if possible.

            freq (int):
                How many iterations to wait between messages.
                Defaults to 1.

            initial (int):
                starting index offset, default=0

            eta_window (int):
                number of previous measurements to use in eta calculation, default=64

            clearline (bool):
                if True messages are printed on the same line otherwise each new
                progress message is printed on new line.
                default=True

            adjust (bool):
                if True `freq` is adjusted based on time_thresh. This may be
                overwritten depending on the setting of verbose.
                default=True

            time_thresh (float):
                desired amount of time to wait between messages if adjust is True
                otherwise does nothing, default=2.0

            show_percent (bool):
                if True show percent progress. Default=True

            show_times (bool):
                if False do not show rate, eta, or wall time.  default=True
                Deprecated. Use show_rate / show_eta / show_wall instead.

            show_rate (bool):
                show / hide rate, default=True

            show_eta (bool):
                show / hide estimated time of arival (i.e. time to completion),
                default=True

            show_wall (bool):
                show / hide wall time, default=False

            stream (typing.IO):
                stream where progress information is written to, default=sys.stdout

            timer (callable):
                the timer object to use. Defaults to :func:`time.perf_counter`.

            enabled (bool): if False nothing happens. default=True

            chunksize (int | None):
                indicates that each iteration processes a batch of this size.
                Iteration rate is displayed in terms of single-items.

            rel_adjust_limit (float):
                Maximum factor update frequency can be adjusted by in a single
                step. default=4.0

            verbose (int):
                verbosity mode, which controls clearline, adjust, and enabled. The
                following maps the value of `verbose` to its effect.
                0: enabled=False,
                1: clearline=True and adjust=True,
                2: clearline=False and adjust=True,
                3: clearline=False and adjust=False.
                Explicit enabled=False and disable=True take precedence.

            homogeneous (bool | str):
                Indicate if the iterable is likely to take a uniform or homogeneous
                amount of time per iteration. When True we can enable a speed
                optimization. When False, the time estimates are more accurate.
                Default to "auto", which attempts to determine if it is safe to use
                True. Has no effect if ``adjust`` is False.

            show_total (bool):
                if True show total time.

            mode (str | None):
                Output mode: legacy, terminal, log, or auto. Omitted uses
                PROGITER_MODE if set, otherwise the historical legacy format.
                Auto chooses log for non-TTY streams. Log is append-only.

            min_interval (float | None):
                Minimum automatic log emission interval in seconds (default 10).
                Overrides PROGITER_MIN_INTERVAL. Explicit refresh bypasses it.

            max_interval (float | None):
                Desired maximum log interval at observation opportunities
                (default 60, or min_interval if larger). Overrides
                PROGITER_MAX_INTERVAL. No background refresh is implied.

            **kwargs:
                Compatibility aliases: file, disable, miniters, mininterval,
                label, length, start, and microseconds. position, dynamic_ncols,
                leave, and smoothing are accepted but do not implement tqdm's
                behavior. Unknown keywords raise ValueError.
        """
        if desc is None:
            desc = ''
        # An explicit disable must not be undone by a verbosity preset.
        explicitly_disabled = not enabled
        if verbose is not None:
            if verbose <= 0:  # nocover
                enabled = False
            elif verbose == 1:  # nocover
                enabled, clearline, adjust = True, True, True
            elif verbose == 2:  # nocover
                enabled, clearline, adjust = True, False, True
            elif verbose >= 3:  # nocover
                enabled, clearline, adjust = True, False, False

        # Potential new additions to the API
        self._microseconds = kwargs.pop('microseconds', False)

        # --- Accept the tqdm api ---
        if kwargs:
            stream = kwargs.pop('file', stream)
            enabled = not kwargs.pop('disable', not enabled)
            miniters = kwargs.pop('miniters', None)
            if miniters is not None and miniters != 0:
                adjust = False
                freq = miniters

            kwargs.pop('position', None)  # API compatibility does nothing
            kwargs.pop('dynamic_ncols', None)  # API compatibility does nothing
            kwargs.pop('leave', True)  # we always leave
            kwargs.pop('smoothing', 0)  # API compatibility, unhandled, could implement

            # Accept the old api keywords
            desc = kwargs.pop('label', desc)
            total = kwargs.pop('length', total)
            enabled = kwargs.pop('enabled', enabled)
            initial = kwargs.pop('start', initial)
            time_thresh = kwargs.pop('mininterval', time_thresh)
        if kwargs:
            raise ValueError('ProgIter given unknown kwargs {}'.format(kwargs))
        # ----------------------------

        enabled = (enabled and not explicitly_disabled and
                   (verbose is None or verbose > 0) and not globally_disabled())
        if not isinstance(freq, int) or freq < 1:
            raise ValueError('freq (or miniters) must be a positive integer')
        if stream is None:
            stream = sys.stdout

        self.mode = resolve_mode(requested_mode(mode), stream)
        self._log_policy = (LogPolicy(min_interval, max_interval)
                            if self.mode == 'log' else None)
        if self._log_policy is not None:
            clearline = False
            # Keep sampling at least as frequently as the desired maximum
            # gap when the existing adaptive scheduler allows it.
            time_thresh = min(time_thresh, self._log_policy.max_interval)
        self.stream = stream
        self.iterable = iterable
        self.desc = desc
        self.total = total
        self.freq = freq
        self._initial_freq = freq
        self.initial = initial
        self.enabled = enabled
        self.adjust = adjust
        self.show_percent = show_percent
        self.show_times = show_times
        self.show_rate = show_rate
        self.show_eta = show_eta
        self.show_total = show_total
        self.show_wall = show_wall
        self.eta_window = eta_window
        self.time_thresh = time_thresh
        self.clearline = clearline
        self.chunksize = chunksize
        self.rel_adjust_limit = rel_adjust_limit
        self.extra = ''
        self._extra_fn: Callable[[], Any] | None = None
        self.started = False
        self.finished = False
        self._status: ProgressStatus = 'created'
        self._iteration_active = False
        self._run_uses_iterable = False
        self._source_exhausted = False

        if timer is None:
            timer = default_timer
        self._timer = timer

        self.homogeneous = homogeneous
        self._likely_homogeneous: bool | None = None

        # indicates if the cursor is currently at the start of a line (True) or
        # if characters have been written with no newline yet.
        self._cursor_at_newline = True

        self._prev_msg_len = 0  # used to ensure lines are fully cleared

        self._reset_internals()

    def __call__(self, iterable: Iterable[_T]) -> Iterator[_T]:
        """
        Overwrites the current iterator with iterable and starts iterating on
        it.

        Warning:
            Using this function is not recommended.

        Args:
            iterable (Iterable):

        Returns:
            Iterable
        """
        if self._iteration_active:
            raise RuntimeError('Cannot replace an active ProgIter iterable')
        self.iterable = iterable
        if self.total is None:
            self.total = _infer_length(iterable)
        return iter(self)

    def __enter__(self: _P) -> _P:
        """
        Returns:
            ProgIter

        Example:
            >>> # can be used as a context manager in iter mode
            >>> n = 3
            >>> with ProgIter(desc='manual', total=n, verbose=3) as prog:
            ...     list(prog(range(n)))
        """
        self.begin()
        return self

    def __exit__(self, ex_type: Type[BaseException] | None, ex_value: BaseException | None, ex_traceback: TracebackType | None) -> Literal[False] | None:
        """
        Args:
            ex_type (Type[BaseException] | None):
            ex_value (BaseException | None):
            ex_traceback (TracebackType | None):

        Returns:
            bool | None
        """
        if ex_type is not None:
            if ex_value is not None:
                self._finish_after_exception(ex_value)
            return False
        self.end()
        return None

    def __iter__(self) -> Iterator[_T]:
        """
        Returns:
            Iterable
        """
        if not self.enabled:
            return iter(self.iterable)
        else:
            return self._iterate()

    @property
    def status(self) -> ProgressStatus:
        """Observed task outcome; disabled iteration does not track lifecycle."""
        return self._status

    def set_extra(self, extra: str | Callable[[], Any]) -> None:
        """
        specify a custom info appended to the end of the next message

        Args:
            extra (str | Callable):
                a constant or dynamically constructed extra message.

        TODO:
            - [ ] extra is a bad name; come up with something better and rename

        Example:
            >>> prog = ProgIter(range(100, 300, 100), show_times=False, verbose=3)
            >>> for n in prog:
            >>>     prog.set_extra('processesing num {}'.format(n))
             0.00% 0/2...
             50.00% 1/2...processesing num 100
             100.00% 2/2...processesing num 200
        """
        if callable(extra):
            self._extra_fn = cast(Callable[[], Any], extra)
        else:
            self._extra_fn = None
        self.extra = extra

    def _reset_internals(self) -> None:
        """
        Initialize all variables used in the internal state
        """
        if self._log_policy is not None:
            self._log_policy.reset()
        # Prepare for iteration
        if self.total is None:
            self.total = _infer_length(self.iterable)

        # Track the total time up to the most recent measurement.
        self._total_seconds = 0

        # Track the current iteration we are on
        self._iter_idx = self.initial

        # Track the last time we displayed a message
        self._display_measurement = Measurement(-1, -1)
        self._display_template_key: tuple[Any, ...] | None = None
        self._display_eta: float | None = None
        self._display_elapsed = 0.0
        self._start_time = 0.0
        self._start_idx = self.initial
        self._measurements: collections.deque[Measurement] = collections.deque()

        # Track the most recent iteration/time a measurement was made
        self._curr_measurement = Measurement(self.initial, 0)

        # Track the number of iterations and time between the last two measurements
        self._measure_countdelta = -1
        self._measure_timedelta = self.time_thresh
        self._display_timedelta = self.time_thresh
        self._next_measure_idx = self._iter_idx + self.freq

        # Primary estimates
        self._est_seconds_left: float | None = None
        self._iters_per_second = 0.0

        # hack flag that should be refactored and removed used to ensure the
        # first message after begin is displayed.
        self._force_next_display = False

        self._update_message_template()

    def begin(self: _P) -> _P:
        """
        Initializes information used to measure progress

        Optional in manual and iterable modes; the first update or iteration
        starts a run lazily. Repeated calls while running do nothing. After a
        run has finished, call reset() before beginning another run.
        Does nothing if this ProgIter is disabled.

        Returns:
            ProgIter:
                a chainable self-reference
        """
        if not self.enabled:
            return self
        if self.finished:
            raise RuntimeError('ProgIter has finished; call reset() before reuse')
        if self.started:
            return self

        if self.total is None:
            self.total = _infer_length(self.iterable)
        self._start_idx = self._iter_idx
        self._next_measure_idx = self._iter_idx + self.freq
        # Time progress was initialized
        self._start_time = self._timer()
        # Last time measures were updated
        self._curr_measurement = Measurement(self._iter_idx, self._start_time)

        # use last few times to compute a more stable average rate
        if self.eta_window is not None and self.eta_window > 0:
            self._measurements = collections.deque([
                self._curr_measurement
            ], maxlen=self.eta_window)
        else:
            self._measurements = collections.deque([
                self._curr_measurement
            ], maxlen=2)

        # self._cursor_at_newline = True
        self._cursor_at_newline = not self.clearline
        self.started = True
        self._status = 'running'

        try:
            self._tryflush()
            self.display_message()
        except BaseException as error:
            self._finish_after_exception(error)
            raise

        # The start message isn't very helpful.
        # If we enable this we could force the first iteration.
        self._force_next_display = self.freq == 1
        return self

    def end(self) -> None:
        """Close a run; an incomplete manual or unexhausted iterable is closed.

        Manual work with no declared total completes on explicit end. An
        iterable completes only when its source is observed to be exhausted.
        This method and close() are idempotent.
        """
        if not self.enabled or self.finished:
            return
        total = self.total
        complete = self._source_exhausted or (
            self.started and not self._run_uses_iterable and
            (total is None or total < 0 or self._iter_idx >= total))
        self._finish('completed' if complete else 'closed')

    def _finish_after_exception(self, error: BaseException) -> None:
        status: ProgressStatus
        if isinstance(error, GeneratorExit):
            status = 'closed'
        elif isinstance(error, KeyboardInterrupt):
            status = 'cancelled'
        else:
            status = 'failed'
        try:
            self._finish(status)
        except BaseException as cleanup_error:
            # Cleanup must not replace the original application exception.
            if hasattr(error, 'add_note'):
                error.add_note('ProgIter cleanup failed: {!r}'.format(cleanup_error))

    # A live adapter needs a terminal snapshot even when the legacy text
    # would be identical to the previous line.
    _always_render_final = False

    def _finish(self, status: ProgressStatus) -> None:
        if not self.enabled or self.finished:
            return
        self.finished = True
        self._status = status
        if not self.started:
            return
        try:
            # Preserve the legacy successful output format. Other outcomes
            # always need a final line, even if the count has not changed.
            if self._curr_measurement.idx != self._iter_idx:
                self._measure_time()
            else:
                # Elapsed time includes time spent after the last count update.
                # Do not replace the last observed rate with a zero-count sample.
                self._total_seconds = self._timer() - self._start_time
            self._update_eta()
            elapsed_changed = (self._total_seconds != self._display_elapsed if self._microseconds
                               else int(self._total_seconds) != int(self._display_elapsed))
            if (self._log_policy is not None or self._always_render_final or status != 'completed' or
                    self._iter_idx != self._display_measurement.idx or
                    self._display_template_key != self._message_template_key() or
                    (self.show_times and self.show_eta and self._display_eta != self._est_seconds_left) or
                    (self.show_times and self.show_total and elapsed_changed)):
                self.display_message()
        finally:
            self.ensure_newline()

    def _iterate(self) -> Iterator[_T]:
        """Count items at yield; finalize on observed exhaustion or closure."""
        if self._iteration_active:
            raise RuntimeError('ProgIter already has an active iterator')
        if self.finished:
            raise RuntimeError('ProgIter has finished; call reset() before reuse')
        self._iteration_active = True
        self._run_uses_iterable = True
        try:
            if not self.started:
                self.begin()
            if self.finished:
                return
            gen = iter(self.iterable)
            # Keep distinct fast and slow loops; no extra wrapper generator on
            # the hot path. A manual step is additive to the yielded count.
            if self.adjust:
                homogeneous: Any = self.homogeneous
                if homogeneous == 'auto':
                    yield from self._homogeneous_check(gen)
                    if self.finished:
                        return
                    homogeneous = self._likely_homogeneous

                if not homogeneous:
                    for item in gen:
                        self._iter_idx += 1
                        yield item
                        if self.finished:
                            return
                        self._slow_path_step_body()
            else:
                homogeneous = True

            if homogeneous:
                for item in gen:
                    self._iter_idx += 1
                    yield item
                    if self.finished:
                        return
                    if self._force_next_display or self._iter_idx >= self._next_measure_idx:
                        self._measure_time()
                        if self._force_next_display or self._display_timedelta >= self.time_thresh:
                            self._scheduled_display()
        except BaseException as error:
            self._finish_after_exception(error)
            raise
        else:
            self._source_exhausted = True
            # Preserve end() as the successful-exhaustion extension point.
            self.end()
        finally:
            self._iteration_active = False

    def _homogeneous_check(self, gen: Iterable[_T]) -> Iterator[_T]:
        # NOTE: We could have a more complex heuristic with negligable
        # overhead and more robustness that checks every n iterations
        # that such that the time call overhead would be negligable.
        # To do this we would need a semi-fast mode that does the fast
        # mode for a fixed number of iterations and then rechecks the
        # slow mode. Or something like that.
        # NOTE: We could also try to find a pseudo property to check to
        # see if things are changing. Is this faster than a call to
        # time.time?
        # Take a few steps in the slow path and then check to see
        # if we should continue or do go down the fast path.
        num_initial_steps = 5

        # A call to time is 50ns, we can accept the overhead if it
        # is only .01% of the total loop time
        overhead_threshold = 50e-9 * 10_000

        slowest = 0.0
        for item in islice(gen, num_initial_steps):
            self._iter_idx += 1
            yield item
            if self.finished:
                return
            self._slow_path_step_body()
            slowest = max(slowest, self._measure_timedelta)

        # We are moving fast, take the faster path
        self._likely_homogeneous = (slowest < overhead_threshold)

    def _slow_path_step_body(self, force: bool = False) -> None:
        # In the slow path, we don't make any assumption about how long
        # iterations take. So on every iteration we must measure the time
        self._measure_time()
        if force:
            self.display_message()
        elif self._display_timedelta >= self.time_thresh:
            self._scheduled_display()

    def _scheduled_display(self) -> None:
        """Automatic display hook, separate from explicit refresh/finalization."""
        if self._log_policy is None:
            self.display_message()
        else:
            self._display_sample(automatic=True)

    def step(self, inc: int = 1, force: bool = False) -> None:
        """
        Manually step progress update, either directly or by an increment.

        Args:
            inc (int): number of steps to increment. Defaults to 1.
            force (bool): if True forces progress display. Defaults to False.

        Example:
            >>> n = 3
            >>> prog = ProgIter(desc='manual', total=n, verbose=3)
            >>> # begin is optional; update/step starts the task lazily
            >>> prog.begin()
            >>> for _ in range(n):
            ...     prog.step()
            >>> prog.end()

        Example:
            >>> n = 3
            >>> # can be used as a context manager in manual mode
            >>> with ProgIter(desc='manual', total=n, verbose=3) as prog:
            ...     for _ in range(n):
            ...         prog.step()
        """
        if not self.enabled:
            return

        if not self.started or self.finished:
            self.begin()
        self._iter_idx += inc
        self._slow_path_step_body(force=force)

    def _adjust_frequency(self) -> None:
        # Adjust frequency so the next print will not happen until
        # approximately `time_thresh` seconds have passed as estimated by
        # iter_idx.

        # If progress was uniform and all time estimates were
        # perfect this would be the new freq to achieve self.time_thresh
        eps = 1E-9
        new_freq = int(self.time_thresh * self._measure_countdelta /
                       max(eps, self._measure_timedelta))
        # But things are not perfect. So, don't make drastic changes
        rel_limit = self.rel_adjust_limit
        max_freq = int(self.freq * rel_limit)
        min_freq = int(self.freq // rel_limit)
        self.freq = max(min(new_freq, max_freq), min_freq, 1)

    def _measure_time(self) -> None:
        """
        Measures the current time and update info about how long we've been
        waiting since the last iteration was displayed.
        """
        _prev_measurement = self._measurements[-1]
        if _prev_measurement.idx == self._iter_idx:
            # Cooperative log observations (e.g. update(0)) advance elapsed
            # time without inventing a count or corrupting the rate window.
            if self._log_policy is not None:
                now = self._timer()
                self._total_seconds = now - self._start_time
                self._display_timedelta = now - self._display_measurement.time
            return

        _curr_measurement = Measurement(self._iter_idx, self._timer())

        self._curr_measurement = _curr_measurement
        self._measurements.append(_curr_measurement)

        self._measure_timedelta = _curr_measurement.time - _prev_measurement.time
        self._measure_countdelta = _curr_measurement.idx - _prev_measurement.idx
        self._total_seconds = _curr_measurement.time - self._start_time

        self._display_timedelta = (self._curr_measurement.time -
                                   self._display_measurement.time)

        # Estimate rate of progress
        if self.eta_window is None or self.eta_window <= 0:
            elapsed = self._total_seconds
            completed = self._curr_measurement.idx - self._start_idx
        else:
            # Smooth out rate with a window
            oldest_idx, oldest_time = self._measurements[0]
            latest_idx, latest_time = self._measurements[-1]
            elapsed = latest_time - oldest_time
            completed = latest_idx - oldest_idx

        if elapsed > 0:
            self._iters_per_second = completed / elapsed
        else:
            self._iters_per_second = 0.0

        self._update_eta()

        # Adjust frequency to stay within time_thresh
        if self.adjust and (self._measure_timedelta < self.time_thresh or
                            self._measure_timedelta > self.time_thresh * 2.0):
            self._adjust_frequency()

        # Mark when our next measurement should be in "fast mode"
        self._next_measure_idx = self._iter_idx + self.freq

    def _update_eta(self) -> None:
        total = self.total
        remaining = None if total is None or total < 0 else total - self._iter_idx
        if self._status in {'closed', 'cancelled', 'failed'} or remaining is None:
            self._est_seconds_left = None
        elif remaining <= 0:
            self._est_seconds_left = 0.0
        elif self.finished or self._iters_per_second <= 0:
            self._est_seconds_left = None
        else:
            self._est_seconds_left = remaining / self._iters_per_second

    def _snapshot(self) -> _ProgressSnapshot:
        self._update_eta()
        total = self.total
        return _ProgressSnapshot(
            desc=self.desc or '', status=self._status,
            completed=self._iter_idx,
            total=total if total is not None and total >= 0 else None,
            initial=self.initial, elapsed=self._total_seconds,
            rate=self._iters_per_second, eta=self._est_seconds_left,
        )

    def _message_template_key(self) -> tuple[Any, ...]:
        return (self.total, self.chunksize, self.clearline, self.show_percent,
                self.show_times, self.show_rate, self.show_eta,
                self.show_total, self.show_wall)

    def _update_message_template(self) -> None:
        self._msg_fmtstr = self._build_message_template()
        self._msg_template_key = self._message_template_key()

    def _build_message_template(self) -> tuple[str, str, str]:
        """
        Defines the template for the progress line

        Returns:
            Tuple[str, str, str]

        Example:
            >>> self = ProgIter()
            >>> print(self._build_message_template()[1].strip())
            {desc} {iter_idx:4d}/?...{extra} rate={rate:{rate_format}} Hz, total={total}...

            >>> self = ProgIter(show_total=False, show_eta=False, show_rate=False)
            >>> print(self._build_message_template()[1].strip())
            {desc} {iter_idx:4d}/?...{extra}

            >>> self = ProgIter(total=0, show_times=True)
            >>> print(self._build_message_template()[1].strip())
            {desc} {percent:03.2f}% {iter_idx:1d}/0...{extra} rate={rate:{rate_format}} Hz, total={total}
        """
        from math import log10, floor
        length_unknown = self.total is None or self.total < 0
        if length_unknown:
            n_chrs = 4
        else:
            if self.total == 0:
                n_chrs = 1
            else:
                total = self.total
                assert total is not None
                n_chrs = int(floor(log10(float(total))) + 1)

        if self.chunksize and not length_unknown:
            msg_body = [
                ('{desc}'),
                (' {percent:03.2f}% of ' + str(self.chunksize) + 'x'),
                ('?' if length_unknown else str(self.total)),
                ('...'),
            ]
        else:
            if self.show_percent and not length_unknown:
                msg_body = [
                    ('{desc}'),
                    (' {percent:03.2f}% {iter_idx:' + str(n_chrs) + 'd}/'),
                    ('?' if length_unknown else str(self.total)),
                    ('...'),
                ]
            else:
                msg_body = [
                    ('{desc}'),
                    (' {iter_idx:' + str(n_chrs) + 'd}/'),
                    ('?' if length_unknown else str(self.total)),
                    ('...'),
                ]

        msg_body.append('{extra} ')

        if self.show_times:
            if self.show_rate:
                msg_body.append('rate={rate:{rate_format}} Hz,')

            if self.show_eta:
                msg_body.append(' eta={eta},' if self.total else '')

            if self.show_total:
                msg_body.append(' total={total}')  # this is total time

            if self.show_wall:
                msg_body.append(', wall={wall}')

        if self.clearline:
            parts = (CLEAR_BEFORE, ''.join(msg_body), '')
        else:
            parts = ('', ''.join(msg_body), AT_END)
        return parts

    def format_message(self) -> str:
        """
        Exists only for backwards compatibility.

        See `format_message_parts` for more recent API.

        Returns:
            str
        """
        return ''.join(self.format_message_parts())

    def format_message_parts(self) -> tuple[str, str, str]:
        r"""
        builds a formatted progress message with the current values.
        This contains the special characters needed to clear lines.

        Returns:
            Tuple[str, str, str]

        Example:
            >>> self = ProgIter(clearline=False, show_times=False)
            >>> print(repr(self.format_message_parts()[1]))
            '    0/?... '
            >>> self.begin()
            >>> self.step()
            >>> print(repr(self.format_message_parts()[1]))
            ' 1/?... '

        Example:
            >>> self = ProgIter(chunksize=10, total=100, clearline=False,
            >>>                 show_times=False, microseconds=True)
            >>> # hack, microseconds=True for coverage, needs real test
            >>> print(repr(self.format_message_parts()[1]))
            ' 0.00% of 10x100... '
            >>> self.begin()
            >>> self.update()  # tqdm alternative to step
            >>> print(repr(self.format_message_parts()[1]))
            ' 1.00% of 10x100... '
        """
        if self._log_policy is not None:
            return '', self._log_policy.format(self, self._snapshot()), AT_END
        from datetime import timedelta
        if self._msg_template_key != self._message_template_key():
            self._update_message_template()
        snapshot = self._snapshot()
        if snapshot.eta is None:
            eta = '?'
        else:
            if self._microseconds:
                eta = str(timedelta(seconds=snapshot.eta))
            else:
                eta = str(timedelta(seconds=int(snapshot.eta)))

        if self._microseconds:
            total = str(timedelta(seconds=snapshot.elapsed))
        else:
            total = str(timedelta(seconds=int(snapshot.elapsed)))

        before, fmtstr, after = self._msg_fmtstr

        if self._extra_fn is not None:
            # User requested a dynamic extra callback.
            extra = self._extra_fn()
        else:
            extra = self.extra

        fmtkw = {
            'desc': self.desc,
            'iter_idx': snapshot.completed,
            'eta': eta,
            'total': total,
            'wall': time.strftime('%Y-%m-%d %H:%M ') + time.tzname[0] if self.show_wall else None,
            'extra': extra,
            'percent': '',
        }

        # similar to tqdm.format_meter
        if self.chunksize and self.total:
            fmtkw.update({
                'percent': snapshot.completed / self.total * 100,
                'rate': snapshot.rate * self.chunksize,
                'rate_format': '4.2f' if snapshot.rate * self.chunksize > .001 else 'g',
            })
        else:
            fmtkw.update({
                'percent': snapshot.completed / self.total * 100 if self.total is not None and self.total > 0 else 0,
                'rate': snapshot.rate,
                'rate_format': '4.2f' if snapshot.rate > .001 else 'g',
            })
        msg = fmtstr.format(**fmtkw)
        if snapshot.status in {'closed', 'cancelled', 'failed'}:
            msg = msg.rstrip() + ' [' + snapshot.status + ']'

        return before, msg, after

    def ensure_newline(self) -> None:
        """
        use before any custom printing when using the progress iter to ensure
        your print statement starts on a new line instead of at the end of a
        progress line

        Example:
            >>> # Unsafe version may write your message on the wrong line
            >>> prog = ProgIter(range(3), show_times=False, freq=2, adjust=False,
            ...                 time_thresh=0)
            >>> for n in prog:
            ...     print('unsafe message')
             0.00% 0/3... unsafe message
            unsafe message
             66.67% 2/3... unsafe message
             100.00% 3/3...
            >>> # apparently the safe version does this too.
            >>> print('---')
            ---
            >>> prog = ProgIter(range(3), show_times=False, freq=2, adjust=False,
            ...                 time_thresh=0)
            >>> for n in prog:
            ...     prog.ensure_newline()
            ...     print('safe message')
             0.00% 0/3...
            safe message
            safe message
             66.67% 2/3...
            safe message
             100.00% 3/3...
        """
        if self.enabled and self._log_policy is None and not self._cursor_at_newline:
            self._write(AT_END)
            self._prev_msg_len = 0
            self._cursor_at_newline = True

    def display_message(self) -> None:
        """
        Writes current progress to the output stream
        """
        if not self.enabled:
            return
        if not self.started:
            if not self.finished:
                self.begin()
            return
        if (self._log_policy is not None and self.finished and
                self._log_policy.last is not None and
                self._log_policy.last.status != 'running'):
            return
        self._display_sample(automatic=False)

    def _display_sample(self, automatic: bool) -> None:
        # Log observations can advance elapsed time even with no new count.
        if (self._curr_measurement.idx != self._iter_idx or
                (self._log_policy is not None and not automatic and not self.finished)):
            self._measure_time()

        if self._log_policy is None:
            self._render_message()
            self._display_measurement = self._curr_measurement
        else:
            # The scheduler's observation clock is separate from the log
            # policy's last emitted record. Suppression does not erase it.
            snap = self._snapshot()
            if not automatic or self._log_policy.should_emit(
                    snap, show_eta=self.show_times and self.show_eta):
                self._render_message()
            self._display_measurement = Measurement(
                self._iter_idx, self._start_time + self._total_seconds)
        self._display_template_key = self._message_template_key()
        self._display_eta = self._est_seconds_left
        self._display_elapsed = self._total_seconds
        self._display_timedelta = 0
        self._force_next_display = False

    def _render_message(self) -> None:
        """Render the current sample using the selected output policy."""
        if self._log_policy is not None:
            self._log_policy.emit(self, self._snapshot())
            return
        before, msg, after = self.format_message_parts()
        msg_len = len(msg)  # TODO account for unicode
        if self.clearline:
            padding = self._prev_msg_len - msg_len
            if padding > 0:
                msg = msg + ' ' * padding
        self._write(''.join([before, msg, after]))
        self._prev_msg_len = msg_len
        self._tryflush()
        self._cursor_at_newline = not self.clearline

    def _tryflush(self) -> None:
        """ flush to the internal stream """
        try:
            # flush sometimes causes issues in IPython notebooks
            self.stream.flush()
        except IOError:  # nocover
            pass

    def _write(self, msg: str) -> None:
        """
        write to the internal stream

        Args:
            msg (str): message to write
        """
        self.stream.write(msg)
