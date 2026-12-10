"""Private hot-state layout and lazy optional kernel selection.

The engine owns all lifecycle and scheduling decisions.  A kernel only
increments live state before yielding and checks the deadline on resume.
"""
import os
import sys


class PythonState:
    __slots__ = ('count', 'deadline', 'finished')

    def __init__(self, count=0, deadline=0, finished=False):
        self.count = count
        self.deadline = deadline
        self.finished = finished


_UNTRIED = object()
_native = _UNTRIED
_KERNEL_ABI = 1
_PYTHON_ABI = "cp310-abi3"
# Amortize extension loading separately from steady-state kernel overhead.
# These are provisional performance policies, not public counting contracts.
_NATIVE_MIN_ITEMS = 4096
_NATIVE_COLD_MIN_ITEMS = 16384


def native_kernel(total, count):
    """Return the optional implementation, without importing it at startup."""
    global _native
    if _native is None:
        return None
    remaining = total - count if type(total) is int and type(count) is int else None
    if remaining is not None and remaining < _NATIVE_MIN_ITEMS:
        return None
    # An unknown-length iterable may contain only one item. Do not load an
    # optional binary for it in a cold process. Once loaded, reuse the kernel.
    if _native is _UNTRIED and _NATIVE_COLD_MIN_ITEMS:
        if remaining is None or remaining < _NATIVE_COLD_MIN_ITEMS:
            return None
    if os.environ.get('PROGITER_DISABLE_NATIVE', '').lower() in {'1', 'true', 'yes', 'on'}:
        return None
    if (sys.implementation.name != 'cpython' or 't' in getattr(sys, 'abiflags', '')
            or not getattr(sys, '_is_gil_enabled', lambda: True)()):
        return None
    if _native is _UNTRIED:
        try:
            # The extension is optional; a pure wheel has no such module.
            from importlib import import_module
            module = import_module("progiter._native")
        except (ImportError, OSError) as exc:
            _native = None
            if not (isinstance(exc, ModuleNotFoundError) and exc.name == 'progiter._native'):
                import warnings
                warnings.warn('ProgIter native accelerator unavailable; using Python: '
                              + str(exc), RuntimeWarning, stacklevel=2)
        else:
            # The optional binary may be left over from an older editable
            # installation. Fail closed to the portable implementation.
            if (getattr(module, 'KERNEL_ABI', None) != _KERNEL_ABI
                    or getattr(module, 'PYTHON_ABI', None) != _PYTHON_ABI
                    or not callable(getattr(module, 'State', None))
                    or not callable(getattr(module, 'Kernel', None))):
                _native = None
                import warnings
                warnings.warn('ProgIter native accelerator has an incompatible kernel ABI or Python ABI; '
                              'rebuild the extension or use Python', RuntimeWarning, stacklevel=2)
            else:
                _native = module
    return _native
