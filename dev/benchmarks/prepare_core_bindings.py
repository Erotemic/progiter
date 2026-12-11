"""Developer entry point for the maintained, build-time-only FFI preparation."""
import subprocess  # shared with the implementation; convenient for test fixtures
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'native'))
from _progiter_ffi_prepare import (FFI_VERSION, digest_tree, narrow_bindings,
                                   prepare, remove_between, remove_once)
