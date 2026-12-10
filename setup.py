"""Optional wheel build; the default remains pure Python and compiler-free."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path
from setuptools import Extension, setup
from setuptools.command.build import build
from setuptools.command.build_ext import build_ext
from setuptools.command.bdist_wheel import bdist_wheel

# Keep the historical explicit "1" build working while the maintained Rust
# wheel path is qualified. Never silently substitute a different backend.
backend = {'': 'none', '0': 'none', '1': 'c', 'c': 'c', 'rust': 'rust'}.get(
    os.environ.get('PROGITER_BUILD_NATIVE', '0'))
if backend is None:
    raise RuntimeError('PROGITER_BUILD_NATIVE must be 0, 1 (legacy C), c, or rust')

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
        if backend == 'rust':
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
            raise RuntimeError(f'Stale Rust notices in {backend} wheel: {notices}')
        super().write_wheelfile(wheelfile_base, generator=generator)


class NativeBuildExt(build_ext):
    def build_extension(self, ext):
        if backend != 'rust':
            return super().build_extension(ext)
        root = Path(__file__).resolve().parent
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
            directory = Path(__file__).resolve().parent / 'progiter'
            for pattern in ('_native.cpython-*.so', '_native.cp*.pyd'):
                for binary in directory.glob(pattern):
                    print(f'Removing obsolete version-specific binary: {binary}')
                    binary.unlink()


extensions = []
options = {}
if backend != 'none':
    if sys.implementation.name != 'cpython' or sysconfig.get_config_var('Py_GIL_DISABLED'):
        raise RuntimeError('native builds require conventional CPython')
    if backend == 'rust' and not sys.platform.startswith('linux'):
        raise RuntimeError('Rust ABI3 is currently qualified only on Linux; use a pure wheel or the C reference')
    extensions = [Extension(
        'progiter._native', ['progiter/_native_src/kernel.c'] if backend == 'c' else [],
        define_macros=[('Py_LIMITED_API', '0x030A0000')],
        py_limited_api=True,
    )]
    options['bdist_wheel'] = {'py_limited_api': 'cp310'}
setup(ext_modules=extensions, options=options, cmdclass={'build': CleanKernelBuild, 'build_ext': NativeBuildExt,
             'bdist_wheel': CleanKernelWheel})
