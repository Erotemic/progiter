"""Append-only presentation and configuration (no progress accounting)."""
from __future__ import annotations

import math
import os
import unicodedata
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from progiter.progiter import ProgIter, _ProgressSnapshot


def requested_mode(mode: str | None) -> str | None:
    """Normalize explicit/environment selection; leave the default to the caller."""
    if mode is None:
        mode = os.environ.get('PROGITER_MODE')
    if mode is None:
        return None
    mode = mode.strip().lower()
    if mode not in {'auto', 'legacy', 'terminal', 'log', 'jsonl', 'silent', 'rich'}:
        raise ValueError(f'Unknown ProgIter mode {mode!r}; choose auto, legacy, terminal, log, jsonl, silent, or rich (manager only)')
    return mode


def resolve_mode(mode: str | None, stream: Any) -> str:
    if mode is None or mode == 'auto':
        try:
            tty = bool(stream.isatty())
        except Exception:
            tty = False
        return 'terminal' if tty and os.environ.get('TERM') != 'dumb' else 'log'
    return mode


def globally_disabled() -> bool:
    value = os.environ.get('PROGITER_DISABLE', '').strip().lower()
    if value in {'', '0', 'false', 'no', 'off'}:
        return False
    if value in {'1', 'true', 'yes', 'on'}:
        return True
    raise ValueError('PROGITER_DISABLE must be a boolean (e.g. 0 or 1)')


def _interval(value: float | None, env: str, default: float) -> float:
    raw = os.environ.get(env, default) if value is None else value
    try:
        result = float(raw)
    except (TypeError, ValueError, OverflowError) as ex:
        raise ValueError(f'{env} / {env[9:].lower()} must be a finite nonnegative number') from ex
    if not math.isfinite(result) or result < 0:
        raise ValueError(f'{env} / {env[9:].lower()} must be a finite nonnegative number')
    return result


def clean_text(value: Any, limit: int = 120) -> str:
    """Bound user-controlled fields and keep each record on one safe line."""
    text = str(value)
    clipped = len(text) > limit
    text = ''.join(' ' if c.isspace() or unicodedata.category(c).startswith('C')
                   else c for c in text[:limit])
    return ' '.join(text.split()) + ('...' if clipped else '')


def encode_record(stream: Any, line: str) -> str:
    encoding = getattr(stream, 'encoding', None)
    if encoding:
        line = line.encode(encoding, errors='backslashreplace').decode(encoding)
    return line + '\n'


def write_record(prog: ProgIter, line: str) -> None:
    prog._write(encode_record(prog.stream, line))
    prog._tryflush()
    prog._cursor_at_newline = True


def _duration(seconds: float) -> str:
    if not math.isfinite(seconds):
        return '?'
    if seconds < 1:
        return f'{max(0.0, seconds):.3g}s'
    return f'{seconds:.0f}s'


def _milestone(snap: _ProgressSnapshot) -> int:
    # Integer arithmetic avoids overflow when counts are large.
    return snap.completed * 10 // snap.total if snap.total else 0


class LogPolicy:
    """Emission decisions depend on the last emitted, not last sampled, state."""

    def __init__(self, min_interval: float | None, max_interval: float | None,
                 *, compact: bool = False):
        self.compact = compact
        self.min_interval = _interval(min_interval, 'PROGITER_MIN_INTERVAL', 10.0)
        self.max_interval = _interval(max_interval, 'PROGITER_MAX_INTERVAL',
                                      max(60.0, self.min_interval))
        if self.max_interval <= 0 or self.max_interval < self.min_interval:
            raise ValueError('max_interval must be positive and >= min_interval')
        self.reset()

    def reset(self) -> None:
        self.last: _ProgressSnapshot | None = None
        self.has_written = False

    def should_emit(self, snap: _ProgressSnapshot, *, show_eta: bool) -> bool:
        prev = self.last
        if prev is None or snap.status != 'running':
            return True
        gap = snap.elapsed - prev.elapsed
        if gap < self.min_interval:
            return False
        if gap >= self.max_interval:
            return True
        if snap.total != prev.total or snap.desc != prev.desc:
            return True
        if snap.total is not None and snap.total > 0:
            if _milestone(snap) != _milestone(prev):
                return True
        elif snap.completed != prev.completed:
            return True
        # A hidden ETA or an unchanged count is not a new ETA observation.
        if not show_eta or snap.completed == prev.completed:
            return False
        # Compare predicted finish times, not remaining times: a normal
        # countdown is not a material ETA revision.
        if snap.eta is not None and prev.eta is None and snap.eta > 0:
            return True
        if snap.eta is not None and prev.eta is not None:
            change = abs((snap.elapsed + snap.eta) - (prev.elapsed + prev.eta))
            if change >= max(10.0, 0.25 * prev.eta):
                return True
        return False

    def format(self, prog: ProgIter, snap: _ProgressSnapshot) -> str:
        prev = self.last
        start = prev is None and snap.status == 'running'
        status = 'started' if start else snap.status
        unchanged = (prev is not None and snap.status == 'running' and
                     snap.completed == prev.completed and snap.elapsed > prev.elapsed)
        desc = clean_text(snap.desc, 100) or 'Progress'
        fields = [f'{desc}: {status}']
        if snap.total is None:
            fields.append(f'count={snap.completed}')
        else:
            fields.append(f'{snap.completed}/{snap.total}')
            if prog.show_percent and snap.total > 0:
                # Avoid displaying 100% prematurely due to rounding.
                fields.append(f'{snap.completed * 100 // snap.total}%')
        if prog.show_times:
            if prog.show_total:
                fields.append(f'elapsed={_duration(snap.elapsed)}')
            if not start and not unchanged and prog.show_rate and snap.rate > 0:
                rate = snap.rate * (prog.chunksize or 1)
                fields.append(f'rate={rate:.3g}/s')
            if snap.status == 'running' and not unchanged and prog.show_eta and snap.eta is not None:
                fields.append(f'ETA={_duration(snap.eta)}')
            if prog.show_wall:
                import time
                fields.append('wall=' + time.strftime('%Y-%m-%d %H:%M:%S'))
        if unchanged:
            fields.append('no count change since previous report' if self.has_written
                          else 'no count change since start')
        extra = prog._extra_fn() if prog._extra_fn is not None else prog.extra
        if extra:
            fields.append(clean_text(extra))
        return ', '.join(fields)

    def emit(self, prog: ProgIter, snap: _ProgressSnapshot) -> None:
        if not (self.compact and self.last is None and snap.status == 'running'):
            write_record(prog, self.format(prog, snap))
            self.has_written = True
        # Preserve the normal emission schedule and event lifecycle even when
        # the initial text record is intentionally omitted.
        self.last = snap
