"""Contract for the no-setup.py PEP 517 adapter."""
from pathlib import Path
import importlib.util
import os
import shutil
import subprocess
import sys
import zipfile
from email.parser import BytesParser

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'native/_progiter_build_backend.py'


@pytest.fixture
def adapter():
    pytest.importorskip('setuptools')
    if not BACKEND.is_file():
        pytest.skip('requires developer checkout')
    spec = importlib.util.spec_from_file_location('_progiter_build_backend', BACKEND)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_uv_cutoff_matches_lock():
    """Strict CI installs must use the same instant in every timezone."""
    from datetime import datetime, timezone
    tomllib = pytest.importorskip('tomllib')
    lock_path = ROOT / 'uv.lock'
    if not lock_path.is_file():
        pytest.skip('requires project lockfile')
    config = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    lock = tomllib.loads(lock_path.read_text(encoding='utf-8'))
    cutoff = config['tool']['uv']['exclude-newer']
    assert isinstance(cutoff, str)
    instant = datetime.fromisoformat(cutoff.replace('Z', '+00:00'))
    assert instant.tzinfo is not None, 'use a timezone-qualified instant, not a local date'
    locked = datetime.fromisoformat(lock['options']['exclude-newer'].replace('Z', '+00:00'))
    assert instant.astimezone(timezone.utc) == locked.astimezone(timezone.utc)


def test_selection(adapter, monkeypatch):
    monkeypatch.delenv('PROGITER_BUILD_NATIVE', raising=False)
    assert adapter._selection() == ('none', {})
    monkeypatch.setenv('PROGITER_BUILD_NATIVE', '1')
    assert adapter._selection() == ('c', {})
    assert adapter._selection({'native': 'rust', 'quiet': 'true'}) == ('rust', {'quiet': 'true'})
    assert adapter._selection({'native': ['none']}) == ('none', {})
    with pytest.raises(ValueError, match='only once'):
        adapter._selection({'native': ['c', 'rust']})
    with pytest.raises(ValueError, match='native must'):
        adapter._selection({'native': 'invalid'})
    with pytest.raises(ValueError, match='Native editable builds are not supported'):
        adapter.get_requires_for_build_editable({'native': 'rust'})


def test_pep517_metadata_and_frontend(tmp_path):
    if os.environ.get('PROGITER_TEST_WHEEL_BUILD') != '1':
        pytest.skip('opt in to packaging integration tests')
    pytest.importorskip('setuptools')
    if not shutil.which('uv'):
        pytest.skip('uv is needed for frontend integration')
    source = tmp_path / 'source'
    source.mkdir()
    for name in ('pyproject.toml', 'README.rst', 'LICENSE', 'MANIFEST.in'):
        shutil.copy2(ROOT / name, source / name)
    for name in ('progiter', 'requirements', 'native'):
        shutil.copytree(ROOT / name, source / name, ignore=shutil.ignore_patterns(
            '__pycache__', '*.so', '*.pyd', '*.pyc', 'vendor', 'target', '_native_licenses'))
    assert not (source / 'setup.py').exists()
    env = dict(os.environ, PROGITER_BUILD_NATIVE='rust')
    # Explicit PEP 517 config wins over inherited environment. Pure wheel
    # and metadata discovery need neither Rust nor the extension binary.
    subprocess.run(['uv', 'build', '--python', sys.executable, '--no-build-isolation',
                    '--wheel', '-C', 'native=none', '--out-dir', str(tmp_path / 'wheel')],
                   cwd=source, env=env, check=True, capture_output=True)
    wheel, = (tmp_path / 'wheel').glob('*.whl')
    assert wheel.name.endswith('-py3-none-any.whl')
    with zipfile.ZipFile(wheel) as zf:
        metadata, = [name for name in zf.namelist() if name.endswith('.dist-info/METADATA')]
        msg = BytesParser().parsebytes(zf.read(metadata))
        assert msg['Name'] == 'progiter'
        assert msg['Description-Content-Type'] == 'text/x-rst'
        assert 'tests' in msg.get_all('Provides-Extra', [])
        assert not any(name.endswith(('.so', '.pyd')) for name in zf.namelist())
    # Explicit metadata preparation must not invoke Cargo, even for Rust.
    (tmp_path / "metadata").mkdir()
    subprocess.run([sys.executable, '-c',
                    'import sys; sys.path.insert(0, "native"); import _progiter_build_backend as b; '
                    'b.prepare_metadata_for_build_wheel(sys.argv[1], {"native": sys.argv[2]})',
                    str(tmp_path / 'metadata'), 'rust' if sys.platform.startswith('linux') else 'none'], cwd=source, env=env, check=True, capture_output=True)
    assert list((tmp_path / 'metadata').glob('*.dist-info/METADATA'))
