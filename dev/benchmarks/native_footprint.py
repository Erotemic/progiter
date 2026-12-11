"""Developer entry point for the shared static binary inspection helpers."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'native'))
from _progiter_native_footprint import (describe, describe_link_map,
                                        check_minimal_runtime, elf_sections)
