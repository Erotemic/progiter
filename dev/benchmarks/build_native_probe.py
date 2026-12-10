"""Build the developer-only CPython probe outside the installed package.

Requires setuptools, a compatible compiler and Python development headers.
This does not change the package's build configuration or runtime dependencies.
"""
import argparse
import hashlib
import json
import os
import sys
import platform
import sysconfig
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    if platform.python_implementation() != 'CPython' or sysconfig.get_config_var('Py_GIL_DISABLED'):
        parser.error('prototype requires a conventional GIL-enabled CPython build')
    from setuptools import Distribution, Extension
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parent / 'native' / 'probe.c'
    dist = Distribution({'ext_modules': [Extension('_progiter_probe', [str(source)],
        define_macros=[('Py_LIMITED_API', '0x030A0000')], py_limited_api=True)]})
    command = dist.get_command_obj('build_ext')
    command.build_lib = str(output)
    command.build_temp = str(output / 'temp')
    command.force = True
    dist.run_command('build_ext')
    binary = Path(command.get_ext_fullpath('_progiter_probe'))
    # An old version-specific build otherwise shadows the stable-ABI probe.
    for pattern in ('_progiter_probe.cpython-*.so', '_progiter_probe.cp*.pyd'):
        for old in output.glob(pattern):
            old.unlink()
    compiler = command.compiler
    manifest = {
        'python': sys.version, 'platform': platform.platform(),
        'python_abi': 'cp310-abi3', 'binary': binary.name,
        'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
        'binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest(),
        'compiler_type': getattr(compiler, 'compiler_type', None),
        'compiler_so': getattr(compiler, 'compiler_so', None),
        'linker_so': getattr(compiler, 'linker_so', None),
        'environment': {k: os.environ[k] for k in ('CC', 'CFLAGS', 'CPPFLAGS', 'LDFLAGS') if k in os.environ},
        'python_cflags': sysconfig.get_config_var('CFLAGS'),
    }
    (output / 'native_build.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(f'Native experiment built in {output}')


if __name__ == '__main__':
    main()
