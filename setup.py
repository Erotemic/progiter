"""Optional wheel build; the default remains pure Python and compiler-free."""
import os
import sys
import sysconfig
from setuptools import Extension, setup

extensions = []
if os.environ.get('PROGITER_BUILD_NATIVE') == '1':
    if sys.implementation.name != 'cpython' or sysconfig.get_config_var('Py_GIL_DISABLED'):
        raise RuntimeError('PROGITER_BUILD_NATIVE=1 requires conventional CPython')
    extensions = [Extension('progiter._native', ['progiter/_native_src/kernel.c'])]
setup(ext_modules=extensions)
