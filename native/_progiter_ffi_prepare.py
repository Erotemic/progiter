"""Prepare a narrow no-std variant of the pinned upstream FFI crate.

For isolated ProgIter native builds. Cargo authenticates registry
sources; this script removes unused APIs, never modifies their implementations.
Do not use this private crate as a general-purpose replacement for PyO3 FFI.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess

FFI_VERSION = '0.29.0'


def digest_tree(root):
    """Record source content, including manifests, but not generated lockfiles."""
    entries = {}
    for path in sorted(root.rglob('*')):
        if path.is_file():
            entries[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return entries


def remove_once(text, snippet):
    if text.count(snippet) != 1:
        raise ValueError(f'upstream FFI source changed: expected exactly one {snippet!r}')
    return text.replace(snippet, '', 1)


def remove_between(text, start, end, *, include_end=False):
    if text.count(start) != 1 or text.count(end) != 1:
        raise ValueError(f'upstream FFI source changed: expected unique boundaries {start!r}, {end!r}')
    left = text.index(start)
    right = text.index(end)
    if right <= left:
        raise ValueError('upstream FFI source changed: reversed boundaries')
    return text[:left] + text[right + (len(end) if include_end else 0):]


def narrow_bindings(root):
    """Fail closed if the pinned source differs from expected structure.

    These wrappers deliberately handle thread attachment during interpreter
    shutdown. We cannot remove their safety behavior and keep the APIs. Instead
    remove the APIs entirely: all ProgIter slots run on attached threads, and
    the kernel never acquires/releases the GIL or restores a thread state.
    """
    changes = {
        'src/lib.rs': lambda s: remove_once(s,
            '#[cfg(not(any(Py_3_14, target_arch = "wasm32")))]\nextern crate std;\n'),
        'src/pystate.rs': lambda s: remove_between(s,
            '// The PyGILState_Ensure function will call pthread_exit',
            'pub use self::raw::PyGILState_Ensure;\n', include_end=True),
        'src/ceval.rs': lambda s: remove_between(s,
            '// PyEval_RestoreThread calls take_gil', '// skipped Py_BEGIN_ALLOW_THREADS'),
        'src/impl_/mod.rs': lambda s: remove_between(s,
            '/// Guard to hang the current thread indefinitely when dropped.',
            '            std::thread::park(); // Block forever.\n        }\n    }\n}\n',
            include_end=True),
    }
    # Compute all changes before writing. A mismatching version must not be
    # left half-patched. Keep every other FFI declaration unchanged.
    updated = {name: transform((root / name).read_text(encoding='utf-8')) for name, transform in changes.items()}
    for name, data in updated.items():
        (root / name).write_text(data, encoding='utf-8', newline='\n')
    return sorted(updated)


def prepare(crate, env, offline=False, *, expected=None, resolver_dir=None):
    """Fetch the exact upstream crate, copy into this experiment, and narrow it.

    A tiny independent resolver discovers the Cargo registry source even when
    the final crate uses a path patch. Never edit the shared Cargo cache.
    """
    fetch = resolver_dir or crate.parent.parent.parent / 'ffi-upstream-resolver'
    fetch.mkdir(exist_ok=False)
    (fetch / 'src').mkdir()
    (fetch / 'src/lib.rs').write_text('')
    (fetch / 'Cargo.toml').write_text(f'''[package]
name = "progiter-ffi-upstream-resolver"
version = "0.0.0"
edition = "2021"
publish = false
[dependencies]
pyo3-ffi = "={FFI_VERSION}"
''')
    if expected is not None:
        # Constrain even the temporary resolver to the tested dependency
        # versions. The actual extension build has a separate --locked graph.
        with (fetch / 'Cargo.toml').open('a') as file:
            for name, version in sorted(expected['resolver_pins'].items()):
                file.write(f'{name} = "={version}"\n')
    cmd = ['cargo', 'metadata', '--format-version', '1']
    if offline:
        cmd.append('--offline')
    metadata = json.loads(subprocess.check_output(cmd, cwd=fetch, env=env, text=True))
    matches = [p for p in metadata['packages'] if p['name'] == 'pyo3-ffi'
               and p['version'] == FFI_VERSION and (p.get('source') or '').startswith('registry+')]
    if len(matches) != 1:
        raise RuntimeError(f'expected registry pyo3-ffi {FFI_VERSION}, got {matches}')
    package = matches[0]
    if expected is not None and package['source'] != expected['registry_source']:
        raise ValueError('registry source differs from the qualified FFI source')
    source = Path(package['manifest_path']).parent
    vendor = crate / 'vendor/pyo3-ffi'
    shutil.copytree(source, vendor)
    # Cargo's registry marker is not part of the source we maintain.
    for marker in ('.cargo-ok', '.cargo-checksum.json'):
        (vendor / marker).unlink(missing_ok=True)
    before = digest_tree(vendor)
    if expected is not None and before != expected['upstream_sha256']:
        raise ValueError('upstream FFI source hashes differ from the qualified source; do not build')
    changed = narrow_bindings(vendor)
    after = digest_tree(vendor)
    if set(before) != set(after) or sorted(name for name in before if before[name] != after[name]) != changed:
        raise ValueError('unexpected FFI source modification')
    if expected is not None and after != expected['patched_sha256']:
        raise ValueError('patched FFI hashes differ from the qualified source; do not build')
    return {'version': FFI_VERSION, 'registry_source': package['source'],
            'upstream_resolver_lock_sha256': hashlib.sha256((fetch / 'Cargo.lock').read_bytes()).hexdigest(),
            'changed_files': changed, 'upstream_sha256': before, 'patched_sha256': after}
