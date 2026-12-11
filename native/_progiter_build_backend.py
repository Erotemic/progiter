"""PEP 517 adapter for optional native builds, with PEP 621 metadata.

Setuptools owns metadata, wheel tags, RECORD, and source distributions. Only
conditional extension selection and native staging are project-specific.
No setup.py, temporary setup script, or runtime packaging dependency.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path
from setuptools import Extension, setup
from setuptools.build_meta import _BuildMetaBackend
from setuptools.command.build import build
from setuptools.command.build_ext import build_ext
from setuptools.command.bdist_wheel import bdist_wheel

ROOT = Path(__file__).resolve().parents[1]


def _selection(config_settings=None):
    settings = dict(config_settings or {})
    explicit = settings.pop('native', None)
    if isinstance(explicit, list):
        if len(explicit) != 1:
            raise ValueError('Specify the native build setting only once')
        explicit = explicit[0]
    choice = os.environ.get('PROGITER_BUILD_NATIVE', '0') if explicit is None else explicit
    backend = {'': 'none', '0': 'none', 'none': 'none', '1': 'c', 'c': 'c', 'rust': 'rust'}.get(choice)
    if backend is None:
        raise ValueError('native must be none, 0, 1 (legacy C), c, or rust')
    return backend, settings


def _remove_kernel_artifacts(directory):
    """Remove only generated private extension files from a staging package."""
    for pattern in ('_native*.so', '_native*.pyd'):
        for binary in directory.glob(pattern):
            if binary.is_file() or binary.is_symlink():
                print(f'Removing stale staged kernel: {binary}')
                binary.unlink()
    notices = directory / '_native_licenses'
    if notices.is_symlink():
        notices.unlink()
    elif notices.is_dir():
        shutil.rmtree(notices)


class CleanKernelBuild(build):
    def run(self):
        # install_lib copies the build tree, including untracked artifacts
        # left by a different ABI or by a previous native build. Start with
        # no staged kernel; build_ext alone supplies the selected binary.
        _remove_kernel_artifacts(Path(self.build_lib) / 'progiter')
        super().run()


class CleanKernelWheel(bdist_wheel):
    def run(self):
        # An interrupted build (or --keep-temp) may leave an install tree.
        # The staging location varies by platform and wheel install scheme.
        for directory in Path(self.bdist_dir).rglob('progiter'):
            if directory.is_dir():
                _remove_kernel_artifacts(directory)
        super().run()

    def write_wheelfile(self, wheelfile_base, generator='bdist_wheel'):
        # Fail before writing a mislabeled wheel, including --skip-build.
        binaries = [p for p in Path(self.bdist_dir).rglob('*')
                    if p.is_file() and p.suffix.lower() in ('.so', '.pyd', '.dll', '.dylib')]
        native = bool(self.distribution.ext_modules)
        valid = (len(binaries) == 1 and binaries[0].parent.name == 'progiter'
                 and binaries[0].name in ('_native.abi3.so', '_native.pyd'))
        if (native and not valid) or (not native and binaries):
            raise RuntimeError(f'Unexpected staged wheel binaries (native={native}): {binaries}')
        # Rust notices/provenance are generated alongside the binary and
        # must never leak into a C or pure wheel from an earlier build.
        notices = [p for p in Path(self.bdist_dir).rglob('_native_licenses') if p.is_dir()]
        if self.distribution.ext_modules and self.distribution.ext_modules[0].sources == []:
            if len(notices) != 1 or not (notices[0] / 'build-provenance.json').is_file():
                raise RuntimeError('Rust wheel missing native dependency notices or provenance')
            report = json.loads((notices[0] / 'build-provenance.json').read_text())
            digest = hashlib.sha256(binaries[0].read_bytes()).hexdigest()
            if (report.get('implementation') != 'rust-nostd'
                    or report.get('python_abi') != 'cp310-abi3'
                    or report.get('minimal_runtime_check') != 'passed'
                    or report.get('footprint', {}).get('binary_sha256') != digest):
                raise RuntimeError('Rust wheel binary does not match validated build provenance')
        elif notices:
            raise RuntimeError(f'Stale Rust notices in non-Rust wheel: {notices}')
        super().write_wheelfile(wheelfile_base, generator=generator)


class NativeBuildExt(build_ext):
    def build_extension(self, ext):
        if ext.sources:
            return super().build_extension(ext)
        root = ROOT
        output = Path(self.get_ext_fullpath(ext.name)).resolve()
        command = [sys.executable, str(root / 'native/build.py'), '--output', str(output)]
        if os.environ.get('PROGITER_NATIVE_OFFLINE') == '1':
            command.append('--offline')
        subprocess.run(command, cwd=root, check=True)

    def run(self):
        super().run()
        if self.inplace and self.extensions:
            # CPython searches version-specific suffixes before abi3. Remove
            # only obsolete in-place binaries for this exact private module,
            # after a successful build, so they cannot shadow the new one.
            directory = ROOT / 'progiter'
            for pattern in ('_native.cpython-*.so', '_native.cp*.pyd'):
                for binary in directory.glob(pattern):
                    print(f'Removing obsolete version-specific binary: {binary}')
                    binary.unlink()


class Backend(_BuildMetaBackend):
    """Narrow adapter: replace setuptools' setup-script execution hook.

    _BuildMetaBackend is a setuptools implementation interface, not a PEP 517
    API. The qualified version range is declared in pyproject.toml and tested
    through real builds; do not silently switch backend on incompatibility.
    """

    def __init__(self, implementation):
        self.implementation = implementation

    def run_setup(self, setup_script='setup.py'):
        backend = self.implementation
        extensions = []
        options = {}
        if backend != 'none':
            if sys.implementation.name != 'cpython' or sysconfig.get_config_var('Py_GIL_DISABLED'):
                raise RuntimeError('native builds require conventional CPython')
            if backend == 'rust' and not (sys.platform.startswith('linux') or sys.platform in {'darwin', 'win32'}):
                raise RuntimeError('Rust ABI3 host is unsupported; use a pure wheel or the C reference')
            extensions = [Extension(
                'progiter._native', ['progiter/_native_src/kernel.c'] if backend == 'c' else [],
                define_macros=[('Py_LIMITED_API', '0x030A0000')], py_limited_api=True,
            )]
            options['bdist_wheel'] = {'py_limited_api': 'cp310'}
        setup(ext_modules=extensions, options=options,
              cmdclass={'build': CleanKernelBuild, 'build_ext': NativeBuildExt,
                        'bdist_wheel': CleanKernelWheel})


def _call(hook, config_settings, *args, pure=False, editable=False, **kwargs):
    implementation, settings = _selection(config_settings)
    if editable and implementation != 'none':
        raise ValueError('Native editable builds are not supported; install editable pure Python and run native/build_inplace.py')
    backend = Backend('none' if pure else implementation)
    return getattr(backend, hook)(*args, config_settings=settings, **kwargs)


def get_requires_for_build_wheel(config_settings=None):
    return _call('get_requires_for_build_wheel', config_settings)


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    return _call('prepare_metadata_for_build_wheel', config_settings, metadata_directory)


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    return _call('build_wheel', config_settings, wheel_directory, metadata_directory=metadata_directory)


def get_requires_for_build_sdist(config_settings=None):
    return _call('get_requires_for_build_sdist', config_settings, pure=True)


def build_sdist(sdist_directory, config_settings=None):
    return _call('build_sdist', config_settings, sdist_directory, pure=True)


def get_requires_for_build_editable(config_settings=None):
    return _call('get_requires_for_build_editable', config_settings, editable=True)


def prepare_metadata_for_build_editable(metadata_directory, config_settings=None):
    return _call('prepare_metadata_for_build_editable', config_settings, metadata_directory, editable=True)


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    return _call('build_editable', config_settings, wheel_directory, metadata_directory=metadata_directory, editable=True)
