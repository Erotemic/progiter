"""Optional wheel build; the default remains pure Python and compiler-free."""
import os
import sys
import sysconfig
from pathlib import Path
from setuptools import Extension, setup
from setuptools.command.build_ext import build_ext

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
setup(ext_modules=extensions, options=options, cmdclass={'build_ext': NativeBuildExt})
