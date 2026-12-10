"""Exercise the SAME cp310-abi3 wheel under explicitly supplied interpreters.

No compiler or package installer is needed. The wheel is unpacked into an
isolated temporary directory and each fresh interpreter loads that directory
with -I -S. CI additionally installs the wheel through pip and runs parity
and reference-ownership tests. Only use trusted local build artifacts.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from check_wheel import check


SMOKE = '''
import sys
sys.path.insert(0, sys.argv[1])
import progiter
assert sys.implementation.name == 'cpython' and sys.version_info >= (3,10)
assert 't' not in getattr(sys, 'abiflags', '')
assert 'progiter._native' not in sys.modules
assert 'progiter.manager' not in sys.modules
assert list(progiter.ProgIter(range(3), mode='silent')) == [0, 1, 2]
assert 'progiter._native' not in sys.modules
p = progiter.ProgIter(range(20000), mode='silent')
it = iter(p)
assert next(it) == 0 and p.n == 1
assert type(p._hot).__module__ == 'progiter._native'
from progiter import _native
assert _native.PYTHON_ABI == 'cp310-abi3'
assert _native.KERNEL_ABI == 1
assert sum(it) == sum(range(1, 20000)) and p.n == 20000
assert p.status == 'completed'
s = _native.State(2**63-1, 2**63+10, False)
assert list(_native.Kernel(s, iter([1, 2]), lambda: None)) == [1, 2]
assert s.count == 2**63+1
import hashlib, json
print(json.dumps({'python': sys.version.split()[0], 'implementation': _native.IMPLEMENTATION,
                  'python_abi': _native.PYTHON_ABI,
                  'binary_sha256': hashlib.sha256(open(_native.__file__, 'rb').read()).hexdigest()}))
'''


def verify(path, pythons):
    check(path, native=True)
    with tempfile.TemporaryDirectory(prefix='progiter-abi3-') as directory:
        root = Path(directory)
        with zipfile.ZipFile(path) as archive:
            archive.extractall(root)
        # Exclude native-disable environment settings from the verification.
        import os
        env = {k: v for k, v in os.environ.items() if not k.startswith('PROGITER_')}
        rows = []
        for command in pythons:
            executable = shutil.which(command)
            if executable is None:
                raise FileNotFoundError(f'Interpreter not found: {command}')
            output = subprocess.check_output([executable, '-I', '-S', '-B', '-c', SMOKE, str(root)],
                                             text=True, env=env, cwd=root, timeout=30)
            row = json.loads(output)
            print(json.dumps(row, sort_keys=True))
            rows.append(row)
        if len({row['binary_sha256'] for row in rows}) != 1:
            raise RuntimeError('different native binary loaded by different interpreters')
    return {'wheel': path.name, 'wheel_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'interpreters': rows}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wheel', type=Path)
    parser.add_argument('--python', action='append', dest='pythons', help='interpreter executable (repeatable)')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = verify(args.wheel.resolve(), args.pythons or [sys.executable])
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + '\n')
