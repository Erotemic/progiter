"""Discover the installed API without a network or optional dependencies."""
from __future__ import annotations

import argparse
from importlib.resources import files

from progiter import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m progiter',
        description='Fast synchronous progress reporting for Python.',
        epilog='Import ProgIter or ProgressManager in Python. Use --examples '
               'for the compact, executable API guide.')
    parser.add_argument('--version', action='version', version=__version__)
    parser.add_argument('--examples', action='store_true',
                        help='print the bundled API guide and examples')
    args = parser.parse_args(argv)
    if args.examples:
        print(files('progiter').joinpath('quickstart.rst').read_text(encoding='utf-8'), end='')
    else:
        parser.print_help()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
