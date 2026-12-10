"""Dependency-free single-line terminal presentation.

No measurement, task ownership, terminal polling thread, or optional imports.
All work here happens at display time, not in the iterator's hot loop.
"""
from __future__ import annotations

import math
import os
import time
import unicodedata
from typing import TYPE_CHECKING, Any

from progiter._log import clean_text

if TYPE_CHECKING:
    from progiter.progiter import ProgIter, _ProgressSnapshot


def terminal_width(stream: Any, ncols: int | None) -> int:
    """Use the actual output stream's terminal, never another stream's fd."""
    if ncols is not None:
        return ncols
    try:
        columns = os.get_terminal_size(stream.fileno()).columns
    except Exception:
        # Some custom text streams do not implement a usable fileno().
        columns = 0
    if columns <= 0:
        try:
            columns = int(os.environ.get('COLUMNS', '80'))
        except ValueError:
            columns = 80
    return columns if columns > 0 else 80


def _cell_width(char: str) -> int:
    if unicodedata.category(char) in {'Mn', 'Me'}:
        return 0
    # Ambiguous-width characters can occupy two columns in some locales.
    # Be conservative; this is a cell-width estimate, not a grapheme engine.
    return 2 if unicodedata.east_asian_width(char) in {'W', 'F', 'A'} else 1


def cell_width(text: str) -> int:
    return len(text) if text.isascii() else sum(_cell_width(char) for char in text)


def clip(text: str, width: int) -> str:
    """Clip sanitized text by estimated cells, keeping combining marks attached."""
    if width <= 0:
        return ''
    if cell_width(text) <= width:
        return text
    # An ASCII marker works on restricted encodings and at narrow widths.
    limit = width - 1
    if text.isascii():
        return text[:limit].rstrip() + '~'
    chars = []
    used = 0
    for char in text:
        cells = _cell_width(char)
        if used + cells > limit:
            break
        if cells or chars:
            chars.append(char)
        used += cells
    return ''.join(chars).rstrip() + '~'


def safe_text(stream: Any, value: Any, limit: int = 200) -> str:
    """Single-line text; escape unsupported characters before width accounting."""
    text = clean_text(value, limit)
    if not text.isascii():
        # Remove variation selectors (which can change the cell width of a base
        # character) and unattached leading marks. clean_text removes controls,
        # bidi formatting and zero-width joiners. Complex grapheme rendering is
        # intentionally best-effort without a Unicode segmentation dependency.
        text = ''.join(c for c in text if not (0xFE00 <= ord(c) <= 0xFE0F or
                                               0xE0100 <= ord(c) <= 0xE01EF))
        # Do not let leading combining marks attach to preceding renderer fields.
        chars = []
        has_base = False
        for char in text:
            if _cell_width(char):
                chars.append(char)
                has_base = not char.isspace()
            elif has_base:
                chars.append(char)
        text = ''.join(chars)
    encoding = getattr(stream, 'encoding', None)
    if encoding:
        text = text.encode(encoding, errors='backslashreplace').decode(encoding)
    return text


def _compact_number(value: float) -> str:
    # Keep ordinary engineering magnitudes readable (not 1.02e+03).
    magnitude = abs(value)
    if magnitude >= 100:
        return f'{value:.0f}'
    if magnitude >= 1:
        places = 1 if magnitude >= 10 else 2
        return f'{value:.{places}f}'.rstrip('0').rstrip('.')
    return f'{value:.3g}'


def duration(seconds: float | None) -> str:
    """Compact elapsed/remaining time, with no misleading day wrapping."""
    if seconds is None or not math.isfinite(seconds) or seconds < 0:
        return '?'
    if seconds == 0:
        return '0s'
    if seconds < 0.001:
        return _compact_number(seconds * 1_000_000) + 'us'
    if seconds < 1:
        return _compact_number(seconds * 1000) + 'ms'
    if seconds < 10:
        return f'{seconds:.2g}s'
    whole = int(seconds)
    if whole < 60:
        return f'{whole}s'
    if whole < 3600:
        m, s = divmod(whole, 60)
        return f'{m}m{s:02d}s'
    if whole < 86400:
        h, m = divmod(whole // 60, 60)
        return f'{h}h{m:02d}m'
    d, h = divmod(whole // 3600, 24)
    return f'{d}d{h:02d}h'


_BYTE_UNITS = ('B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB', 'EiB', 'ZiB', 'YiB')


def _byte_scale(value: int | float) -> tuple[int, str]:
    index = 0
    scale = 1
    while index < len(_BYTE_UNITS) - 1 and abs(value) >= scale * 1024:
        index += 1
        scale *= 1024
    return scale, _BYTE_UNITS[index]


def _scaled(value: int | float, scale: int) -> str:
    if scale == 1 and isinstance(value, int):
        return f'{value:,}'
    return _compact_number(value / scale)


def _count(prog: ProgIter, snap: _ProgressSnapshot, unit: str) -> str:
    count, total = snap.completed, snap.total
    if prog.chunksize and prog.chunksize != 1:
        # The engine counts chunks; only its displayed rate is multiplied.
        unit = 'chunks'
    if unit in {'byte', 'bytes', 'B'}:
        scale, suffix = _byte_scale(count)
        counts = _scaled(count, scale)
        if total is not None:
            total_scale, total_suffix = _byte_scale(total)
            if total_scale != scale:
                return f'{counts} {suffix}/{_scaled(total, total_scale)} {total_suffix}'
            counts += '/' + _scaled(total, total_scale)
        return f'{counts} {suffix}'
    counts = f'{count:,}'
    if total is not None:
        counts += f'/{total:,}'
    if unit != 'item':
        counts += ' ' + unit
    return counts


def _rate(prog: ProgIter, snap: _ProgressSnapshot, unit: str) -> str:
    rate = snap.rate * (prog.chunksize or 1)
    if not math.isfinite(rate) or rate <= 0:
        return '?/s'
    if unit in {'byte', 'bytes', 'B'}:
        scale, suffix = _byte_scale(rate)
        return f'{_scaled(rate, scale)} {suffix}/s'
    scale = 1
    for prefix in ('', 'k', 'M', 'G', 'T', 'P', 'E'):
        if rate < scale * 1000 or prefix == 'E':
            return f'{_scaled(rate, scale)}{prefix} {unit}/s'
        scale *= 1000
    raise AssertionError('unreachable')


def format_terminal(prog: ProgIter, snap: _ProgressSnapshot, width: int) -> str:
    """Project a sample into a width-limited line with prioritized fields.

    Reserve the rightmost column to avoid terminal autowrap. Preserve outcome
    and count before optional timings, decorations, or application postfix.
    """
    budget = max(0, width - 1)
    stream = prog.stream
    unit = safe_text(stream, prog._unit, 24) or 'item'
    desc = safe_text(stream, snap.desc)
    extra = prog._extra_fn() if prog._extra_fn is not None else prog.extra
    terminal = snap.status not in {'created', 'running'}
    status = snap.status if terminal else ''
    count = _count(prog, snap, unit)
    total = snap.total
    known = total is not None and total > 0
    percent = (f'{snap.completed * 100 // total}%'
               if total is not None and total > 0 and prog.show_percent else '')
    core = ' '.join(filter(None, (percent, count, status)))
    if cell_width(core) > budget:
        # Drop percentage before dropping an exact count or outcome.
        core = ' '.join(filter(None, (count, status)))
        if cell_width(core) > budget:
            if status:
                core = status + (' ' + clip(count, budget - cell_width(status) - 1)
                                 if budget > cell_width(status) + 1 else '')
            return clip(core, budget)
        percent = ''

    # Allocate a minimum description fragment, if possible. Additional width
    # is spent on useful measurements before a longer description or bar.
    remaining = budget - cell_width(core)
    desc_budget = min(cell_width(desc), 12, max(0, remaining - 2))
    if desc_budget < 3:
        desc_budget = 0
    if desc_budget:
        remaining -= desc_budget + 2  # ': '
    # Keep a short visual indicator in ordinary-sized terminal windows.
    # On very narrow terminals the numerical progress is sufficient.
    bar_width = 5 if percent and width >= 60 and remaining >= 8 else 0
    if bar_width:
        remaining -= bar_width + 3
    fields = []
    if prog.show_times:
        if prog.show_eta and not terminal and known:
            fields.append('ETA ' + duration(snap.eta))
        if prog.show_total:
            fields.append(duration(snap.elapsed) + ' elapsed')
        if prog.show_rate:
            fields.append(_rate(prog, snap, unit))
        if prog.show_wall:
            fields.append(time.strftime('%Y-%m-%d %H:%M:%S'))
    suffix = ''
    for field in fields:
        text = ' | ' + field
        cells = cell_width(text)
        if cells <= remaining:
            suffix += text
            remaining -= cells
    # Give description more room before decorative progress bar and extras.
    if desc_budget:
        added = min(remaining, cell_width(desc) - desc_budget)
        desc_budget += added
        remaining -= added
    # Allow explicitly supplied metadata a useful fragment before growing
    # the decorative bar beyond its reserved minimum.
    if extra and remaining >= 8:
        postfix = clip(safe_text(stream, extra), remaining - 3)
        if postfix:
            suffix += ' | ' + postfix
            remaining -= 3 + cell_width(postfix)
    if percent:
        if bar_width:
            bar_width += min(20 - bar_width, remaining)
        elif remaining >= 8:
            bar_width = min(20, remaining - 3)
    if bar_width and total is not None and total > 0:
        filled = max(0, min(bar_width, int(snap.completed * bar_width // total)))
        core = '[' + '#' * filled + '-' * (bar_width - filled) + '] ' + core
    prefix = clip(desc, desc_budget) + ': ' if desc_budget else ''
    return prefix + core + suffix


def supports_erase(stream: Any) -> bool:
    """Use ANSI erase-to-end only for a detected non-dumb POSIX terminal."""
    if os.name != 'posix' or os.environ.get('TERM', '') in {'', 'dumb'}:
        return False
    try:
        return bool(stream.isatty())
    except Exception:
        return False
