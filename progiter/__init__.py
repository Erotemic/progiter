"""Fast synchronous progress reporting with no mandatory dependencies.

Use ProgIter for a loop or manual updates; ProgressManager coordinates
multiple tasks and optional Rich presentation. Use mode='log' for sparse
append-only captured output. The default format is unchanged.

Run ``python -m progiter --examples`` for the installed guide, or see
https://progiter.readthedocs.io/en/latest/ for full documentation.

Example:
    >>> from progiter import ProgIter
    >>> prog = ProgIter(range(3), desc='Compute', mode='log')
    >>> # xdoctest: +IGNORE_WANT
    >>> assert list(prog) == [0, 1, 2]
    >>> assert prog.n == 3 and prog.status == 'completed'
"""

__autogen__ = """
mkinit ~/code/progiter/progiter/__init__.py -w
"""

__version__ = '2.1.0'
from progiter import manager
from progiter import progiter

from progiter.manager import (ProgressManager,)
from progiter.progiter import (ProgIter,)

__all__ = ['ProgIter', 'ProgressManager', 'manager', 'progiter']
