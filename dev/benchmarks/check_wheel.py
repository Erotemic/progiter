"""Check that a wheel's binary contents agree with its distribution tags."""
import argparse
from email.parser import BytesParser
from pathlib import Path
import zipfile
import subprocess
import sys


def check(path, native):
    # Both the filename and internal WHEEL tags are installer contracts.
    python_tag, abi_tag, platform_tag = path.stem.rsplit('-', 3)[-3:]
    if native and (python_tag, abi_tag) != ('cp310', 'abi3'):
        raise ValueError(f'Expected cp310-abi3 wheel filename: {path.name}')
    if not native and (python_tag, abi_tag, platform_tag) != ('py3', 'none', 'any'):
        raise ValueError(f'Expected pure wheel filename: {path.name}')
    with zipfile.ZipFile(path) as wheel:
        names = wheel.namelist()
        metadata, = [name for name in names if name.endswith('.dist-info/WHEEL')]
        info = BytesParser().parsebytes(wheel.read(metadata))
        binaries = [name for name in names if name.endswith(('.so', '.pyd', '.dll', '.dylib'))]
        tags = info.get_all('Tag', [])
        expected = [name for name in binaries if name in {'progiter/_native.abi3.so', 'progiter/_native.pyd'}
                    or (name.startswith('progiter/_native.abi3-') and name.endswith('.so'))]
        filename_tags = {f'{python_tag}-{abi_tag}-{platform}' for platform in platform_tag.split('.')}
        if set(tags) != filename_tags:
            raise ValueError(f'Filename and WHEEL tags disagree: {path.name}, {tags}')
        if native:
            if len(expected) != 1 or len(binaries) != 1 or info['Root-Is-Purelib'] != 'false' or not tags or any(not tag.startswith('cp310-abi3-') or tag.endswith('-any') for tag in tags):
                raise ValueError(f'Native wheel must be cp310-abi3 with one stable-ABI binary; got: {tags}, {binaries}')
        else:
            if binaries or info['Root-Is-Purelib'] != 'true' or tags != ['py3-none-any']:
                raise ValueError(f'Pure wheel has unexpected tags or contents: {tags}, {binaries}')
    print(f'{path.name}: {path.stat().st_size} bytes; tags={tags}; binaries={binaries}')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('wheel', type=Path)
    p.add_argument('--native', action='store_true')
    p.add_argument('--audit', action='store_true', help='require abi3audit for native wheels')
    a = p.parse_args()
    check(a.wheel, a.native)
    if a.audit:
        if not a.native:
            p.error('--audit requires --native')
        subprocess.run([sys.executable, '-m', 'abi3audit', '--strict', str(a.wheel)], check=True)
