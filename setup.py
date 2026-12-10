"""Optional wheel build; the default remains pure Python and compiler-free."""
import os
import sys
import sysconfig
from pathlib import Path
from setuptools import Extension, setup
from setuptools.command.build import build
from setuptools.command.build_ext import build_ext
from setuptools.command.bdist_wheel import bdist_wheel

def _remove_kernel_artifacts(directory):
    """Remove only generated private extension files from a staging package."""
    for pattern in ('_native*.so', '_native*.pyd'):
        for binary in directory.glob(pattern):
            if binary.is_file() or binary.is_symlink():
                print(f'Removing stale staged kernel: {binary}')
                binary.unlink()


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
        super().write_wheelfile(wheelfile_base, generator=generator)


class NativeBuildExt(build_ext):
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
if os.environ.get('PROGITER_BUILD_NATIVE') == '1':
    if sys.implementation.name != 'cpython' or sysconfig.get_config_var('Py_GIL_DISABLED'):
        raise RuntimeError('PROGITER_BUILD_NATIVE=1 requires conventional CPython')
    extensions = [Extension(
        'progiter._native', ['progiter/_native_src/kernel.c'],
        define_macros=[('Py_LIMITED_API', '0x030A0000')],
        py_limited_api=True,
    )]
    options['bdist_wheel'] = {'py_limited_api': 'cp310'}
setup(ext_modules=extensions, options=options, cmdclass={'build': CleanKernelBuild, 'build_ext': NativeBuildExt,
             'bdist_wheel': CleanKernelWheel})
