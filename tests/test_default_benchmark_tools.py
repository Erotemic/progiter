"""Exercise the independent default-policy benchmark without timing assertions."""
from pathlib import Path
import json
import os
import subprocess
import sys
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / 'dev/benchmarks'


@pytest.fixture
def defaults(monkeypatch):
    if not (DEV / 'bench_defaults.py').is_file():
        pytest.skip('developer sources not present')
    monkeypatch.syspath_prepend(str(DEV))
    import bench_defaults
    return bench_defaults


def test_timed_capture_boundary(defaults, tmp_path):
    path = tmp_path / 'stdout.bin'
    prefix = b'x' * 65530  # marker crosses the read-block boundary
    output = b'10/10\r\n\x1b[0m'
    path.write_bytes(prefix + defaults.CAPTURE_MARKER + output)
    metrics = defaults.output_metrics(path, timed=True)
    assert metrics['prefix_bytes'] == len(prefix)
    assert metrics['bytes'] == len(output)
    assert metrics['lines'] == metrics['carriage_returns'] == metrics['escapes'] == 1
    assert metrics['non_whitespace_bytes'] == len(output) - 2
    path.write_bytes(b'\n')
    assert defaults.output_metrics(path)['non_whitespace_bytes'] == 0
    with pytest.raises(RuntimeError, match='Missing timed capture'):
        defaults.output_metrics(path, timed=True)


def test_progressbar2_selection_guard(defaults, monkeypatch):
    # Simulate adapter contract, not actual native package validation.
    progressbar = ModuleType('progressbar')
    progressbar.__path__ = []
    bar = ModuleType('progressbar.bar')
    progressbar.bar = bar
    progressbar.progressbar = lambda src: (item for item in src)
    monkeypatch.setitem(sys.modules, 'progressbar', progressbar)
    monkeypatch.setitem(sys.modules, 'progressbar.bar', bar)
    bar._FastBarIterator = None

    def pure_version(name):
        if name == 'speedups':
            raise defaults.metadata.PackageNotFoundError(name)
        return '4.7.1'

    monkeypatch.setattr(defaults.metadata, 'version', pure_version)
    factory, version = defaults.load('progressbar2', Path('.'))
    assert version == '4.7.1'
    _, task = factory(range(5))
    assert defaults.selection('progressbar2', task, iter(task), 5) == 'builtins.generator'
    with pytest.raises(RuntimeError, match='did not load'):
        defaults.load('progressbar2-fast', Path('.'))

    class FakeNative:
        pass

    bar._FastBarIterator = FakeNative
    with pytest.raises(RuntimeError, match='unexpectedly loaded'):
        defaults.load('progressbar2', Path('.'))
    monkeypatch.setattr(defaults.metadata, 'version', lambda name: '4.7.1')
    with pytest.raises(RuntimeError, match='without speedups'):
        defaults.load('progressbar2', Path('.'))
    defaults.load('progressbar2-fast', Path('.'))
    with pytest.raises(RuntimeError, match='actual iterator'):
        defaults.selection('progressbar2-fast', task, iter(task), 5)
    assert defaults.selection('progressbar2-fast', None, FakeNative(), 5).endswith('FakeNative')


def test_default_benchmark_subprocess(defaults, tmp_path):
    # A local in-place binary must not contaminate the pure test artifact.
    import shutil
    root = tmp_path / 'pure'
    shutil.copytree(ROOT / 'progiter', root / 'progiter', ignore=shutil.ignore_patterns(
        '*.so', '*.pyd', '__pycache__', '_native_licenses'))
    out = tmp_path / 'run'
    sinks = ['file', 'pty'] if os.name == 'posix' else ['file']
    subprocess.run([sys.executable, str(DEV / 'bench_defaults.py'), 'run',
                    '--artifact', f'pure:python={root}', '--sink', *sinks,
                    '--items', '16384', '--rounds', '2', '--warmup', '1',
                    '--body', 'arithmetic', '--output', str(out)], check=True,
                   capture_output=True, timeout=60)
    report = json.loads((out / 'report.json').read_text())
    assert len(report['order']) == 2 * len(sinks)
    for sink in sinks:
        rows = report['variants']['pure']['cells'][f'{sink}/range/arithmetic']
        assert len(rows) == 2
        for row in rows:
            assert row['stdout_tty'] == (sink == 'pty')
            assert row['rows']['wrapped']['selected'] == 'python'
            assert row['rows']['wrapped']['checksum'] == row['rows']['bare']['checksum']
            assert row['capture']['stdout']['non_whitespace_bytes'] > 0
            assert row['capture']['stdout']['prefix_bytes'] > 0  # warmup
            assert row['capture']['stderr']['bytes'] == 0
            assert row['native_binary_sha256'] is None
            assert (out / row['capture_path'] / 'stdout.bin').is_file()
