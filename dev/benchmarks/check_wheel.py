"""Check that a wheel's binary contents agree with its distribution tags."""
import argparse
from email.parser import BytesParser
from pathlib import Path
import zipfile


def check(path, native):
    with zipfile.ZipFile(path) as wheel:
        names = wheel.namelist()
        metadata, = [name for name in names if name.endswith('.dist-info/WHEEL')]
        info = BytesParser().parsebytes(wheel.read(metadata))
        binaries = [name for name in names if name.endswith(('.so', '.pyd', '.dll', '.dylib'))]
        tags = info.get_all('Tag', [])
        expected = [name for name in binaries if name.startswith('progiter/_native.') and name.endswith(('.so', '.pyd'))]
        if native:
            if len(expected) != 1 or len(binaries) != 1 or info['Root-Is-Purelib'] != 'false' or not tags or any(tag.endswith('-any') for tag in tags):
                raise ValueError(f'Native wheel has unexpected tags or contents: {tags}, {binaries}')
        else:
            if binaries or info['Root-Is-Purelib'] != 'true' or tags != ['py3-none-any']:
                raise ValueError(f'Pure wheel has unexpected tags or contents: {tags}, {binaries}')
    print(f'{path.name}: {path.stat().st_size} bytes; tags={tags}; binaries={binaries}')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('wheel', type=Path)
    p.add_argument('--native', action='store_true')
    a = p.parse_args()
    check(a.wheel, a.native)
