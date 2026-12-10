"""Build a validated PEP 517 native wheel and install its private binary locally.

Developer tool only. Ordinary installations use the wheel frontend. Build in
an isolated distribution directory and do not overwrite the source binary
until the newly built wheel has passed an isolated execution smoke test.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from _progiter_build_backend import build_wheel

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--implementation', required=True, choices=['c', 'rust'])
    args = parser.parse_args()
    os.chdir(ROOT)
    expected = 'c' if args.implementation == 'c' else 'rust-nostd'
    with tempfile.TemporaryDirectory(prefix='progiter-inplace-') as directory:
        root = Path(directory)
        wheel = root / build_wheel(str(root), {'native': args.implementation})
        unpacked = root / 'unpacked'
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(unpacked)
        package = unpacked / 'progiter'
        binaries = [p for p in package.iterdir() if p.name in ('_native.abi3.so', '_native.pyd')]
        binary, = binaries
        # Check automatic selection and the ABI, without importing the checkout.
        subprocess.run([sys.executable, '-I', '-S', '-B', '-c', '''
import sys
sys.path.insert(0, sys.argv[1])
import progiter
assert 'progiter._native' not in sys.modules
p = progiter.ProgIter(range(20000), mode='silent')
it = iter(p)
assert next(it) == 0
assert type(p._hot).__module__ == 'progiter._native'
assert sum(it) == sum(range(1, 20000))
from progiter import _native
assert _native.IMPLEMENTATION == sys.argv[2]
assert _native.PYTHON_ABI == 'cp310-abi3'
''', str(unpacked), expected], cwd=unpacked, check=True,
                       env={k: v for k, v in os.environ.items() if not k.startswith('PROGITER_')}, timeout=30)
        destination = ROOT / 'progiter'
        # Stage on the same filesystem so replacement is atomic.
        with tempfile.TemporaryDirectory(prefix='.native-stage-', dir=destination) as staging:
            stage = Path(staging)
            shutil.copy2(binary, stage / binary.name)
            notices = package / '_native_licenses'
            if notices.exists():
                shutil.copytree(notices, stage / '_native_licenses')
            os.replace(stage / binary.name, destination / binary.name)
            old_notices = destination / '_native_licenses'
            if old_notices.is_symlink():
                old_notices.unlink()
            elif old_notices.exists():
                shutil.rmtree(old_notices)
            if notices.exists():
                os.replace(stage / '_native_licenses', old_notices)
            for pattern in ('_native*.so', '_native*.pyd'):
                for old in destination.glob(pattern):
                    if old.name != binary.name:
                        old.unlink()
        print(f'Installed {expected} ABI3 binary: {destination / binary.name}')


if __name__ == '__main__':
    main()
