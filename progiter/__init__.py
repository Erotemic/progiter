"""Fast synchronous progress reporting with no mandatory dependencies.

Use ProgIter for a loop or manual updates; ProgressManager coordinates
multiple tasks and optional Rich presentation. Use mode='log' for sparse
append-only captured output, mode='jsonl' for structured events, and
snapshot() for immutable observations. By default use stream-aware terminal
or append-only log output; mode='legacy' preserves the old format.

Run ``python -m progiter --examples`` for the installed guide, or see
https://progiter.readthedocs.io/en/latest/ for full documentation.

Example:
    >>> from progiter import ProgIter
    >>> prog = ProgIter(range(3), desc='Compute', mode='log')
    >>> # xdoctest: +IGNORE_WANT
    >>> assert list(prog) == [0, 1, 2]
    >>> assert prog.n == 3 and prog.status == 'completed'
"""

# Public exports are maintained explicitly to preserve lazy manager loading.

__version__ = '2.1.0'
from progiter import progiter

from progiter.progiter import (ProgIter,)
from progiter._events import ProgressSnapshot, ProgressEvent, ProgressStatus
from progiter._manual import ProgressUpdates, ProgressStream

__all__ = ['ProgIter', 'ProgressManager', 'ProgressSnapshot', 'ProgressEvent', 'ProgressStatus', 'ProgressUpdates', 'ProgressStream', 'manager', 'progiter']


# The common single-loop path should not import the manager or the executor
# stack. Keep the public names discoverable and preserve their identity.
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from progiter import manager as manager
    from progiter.manager import ProgressManager as ProgressManager


def __getattr__(name: str):
    if name in {'manager', 'ProgressManager'}:
        from importlib import import_module
        module = import_module('.manager', __name__)
        globals()['manager'] = module
        globals()['ProgressManager'] = module.ProgressManager
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(__all__))
