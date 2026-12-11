"""Describe a local native binary without loading or executing it.

Compressed size is a reproducible DEFLATE proxy for wheel payload size, not
an estimate of total wheel size or resident memory. ELF inspection is optional.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import shutil
import struct
import subprocess
import zlib


# readelf -SW, whose wide form has one section per line. Ignore section zero.
SECTION = re.compile(r'^\s*\[\s*[1-9]\d*\]\s+(\S+)\s+(\S+)\s+[0-9a-fA-F]+\s+'
                     r'[0-9a-fA-F]+\s+([0-9a-fA-F]+)\s+[0-9a-fA-F]+(?:\s|$)')


def elf_sections(text):
    result = {}
    for line in text.splitlines():
        match = SECTION.match(line)
        if match:
            name, kind, size = match.groups()
            result[name] = {'type': kind, 'bytes': int(size, 16)}
    return result


def describe(path):
    path = Path(path)
    data = path.read_bytes()
    result = {'binary_bytes': len(data),
              'binary_sha256': hashlib.sha256(data).hexdigest(),
              'deflate_bytes': len(zlib.compress(data, level=9)),
              'elf': None}
    if data[:2] == b'MZ':
        result['pe'] = {'needed': pe_imports(data)}
        return result
    if data[:4] in (b'\xcf\xfa\xed\xfe', b'\xfe\xed\xfa\xcf'):
        if shutil.which('otool') and shutil.which('nm'):
            deps = subprocess.check_output(['otool', '-L', str(path)], text=True)
            symbols = subprocess.check_output(['nm', '-u', str(path)], text=True)
            result['macho'] = {
                'needed': [line.strip().split(' (', 1)[0] for line in deps.splitlines()[1:] if line.startswith((' ', '\t'))],
                'dynamic_imports': [line.split()[-1] for line in symbols.splitlines() if line.split()],
            }
        return result
    if data[:4] != b'\x7fELF' or not shutil.which('readelf'):
        return result
    # No ldd: it may execute the input. Only inspect its static metadata.
    sections = subprocess.check_output(['readelf', '-SW', str(path)], text=True)
    dynamic = subprocess.check_output(['readelf', '-dW', str(path)], text=True)
    symbols = subprocess.check_output(['readelf', '--dyn-syms', '-W', str(path)], text=True)
    rows = elf_sections(sections)
    categories = dict(code=0, readonly_data=0, unwind=0, relocations=0,
                      dynamic_symbols=0, static_symbols=0, debug=0, other=0)
    for name, row in rows.items():
        if row['type'] == 'NOBITS':
            continue  # no file payload
        if name.startswith(('.text', '.plt', '.init', '.fini')) and not name.endswith('_array'):
            category = 'code'
        elif name.startswith(('.rodata', '.data.rel.ro')):
            category = 'readonly_data'
        elif name.startswith(('.eh_frame', '.gcc_except_table', '.ARM.exidx', '.ARM.extab')):
            category = 'unwind'
        elif name.startswith(('.rel.', '.rela.', '.relr.')):
            category = 'relocations'
        elif name.startswith(('.dynsym', '.dynstr', '.gnu.hash', '.gnu.version', '.hash')):
            category = 'dynamic_symbols'
        elif name in ('.symtab', '.strtab', '.shstrtab'):
            category = 'static_symbols'
        elif name.startswith(('.debug', '.zdebug')):
            category = 'debug'
        else:
            category = 'other'
        categories[category] += row['bytes']
    imports = []
    exports = []
    for line in symbols.splitlines():
        fields = line.split()
        if len(fields) >= 8 and fields[0].endswith(':') and fields[0][:-1].isdigit():
            name = fields[7].split('@', 1)[0]
            (imports if fields[6] == 'UND' else exports).append(name)
    result['elf'] = {
        'sections': rows, 'section_bytes_by_category': categories,
        'headers_padding_unattributed_bytes': len(data) - sum(categories.values()),
        'needed': re.findall(r'\(NEEDED\).*?\[(.*?)\]', dynamic),
        'dynamic_imports': sorted(set(imports)),
        'dynamic_exports': sorted(set(exports)),
        'dynamic_symbol_count': sum(bool(re.match(r'^\s*\d+:', line)) for line in symbols.splitlines()),
    }
    return result


# GNU ld and lld maps differ in presentation; identify archive names without
# depending on column formatting. Fat LTO can combine archives into an object,
# so absence in the map is supporting evidence, not proof of no_std.
RUST_ARCHIVE = re.compile(r'\blib(std|core|alloc|panic_abort|panic_unwind|compiler_builtins|pyo3_ffi|libc)-[0-9a-f]+\.rlib\b')


def describe_link_map(path):
    path = Path(path)
    data = path.read_bytes()
    text = data.decode(errors='replace')
    return {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data),
            'rust_archives_seen': sorted(set(RUST_ARCHIVE.findall(text)))}


def check_minimal_runtime(footprint, link_map=None):
    """Fail early for obvious runtime linkage mistakes.

    The real no_std gate is the crate's explicit panic handler: linking std
    causes a duplicate lang item at compile time. This additionally checks
    ELF artifacts, catching a dynamic libstd or unresolved Rust runtime.
    System libc and compiler builtins are permitted; this is not no-libc.
    """
    elf = footprint.get('elf')
    if elf is None or 'dynamic_imports' not in elf:
        raise ValueError('minimal runtime check requires ELF dynamic symbols')
    if any(name.startswith('libstd-') or name.startswith('libstd.so')
           or re.match(r'libpython3\.\d', name) for name in elf['needed']):
        raise ValueError(f'unexpected runtime dependency: {elf["needed"]}')
    bad = [name for name in elf['dynamic_imports']
           if 'rust_eh_personality' in name or name.startswith(('__rust_alloc', '__rust_dealloc', '__rust_realloc'))]
    if bad:
        raise ValueError(f'unresolved Rust runtime symbols: {bad}')
    if link_map and ('std' in link_map['rust_archives_seen'] or 'panic_unwind' in link_map['rust_archives_seen']):
        raise ValueError(f'unexpected Rust runtime archives: {link_map}')


# PE import-directory inspection needs no build dependency or executable loader.
# The image is compiler output, but still validate every offset before reading.
def pe_imports(data):
    def unpack(fmt, offset):
        if offset < 0 or offset + struct.calcsize(fmt) > len(data):
            raise ValueError('truncated PE image')
        return struct.unpack_from(fmt, data, offset)

    if data[:2] != b'MZ':
        raise ValueError('expected PE image')
    pe, = unpack('<I', 0x3c)
    if data[pe:pe + 4] != b'PE\0\0':
        raise ValueError('invalid PE signature')
    _, section_count, _, _, _, optional_size, _ = unpack('<HHIIIHH', pe + 4)
    optional = pe + 24
    magic, = unpack('<H', optional)
    if magic != 0x20b:
        raise ValueError('expected 64-bit PE32+ image')
    directory_count, = unpack('<I', optional + 108)
    if directory_count < 2 or optional_size < 128:
        raise ValueError('missing PE import directory')
    import_rva, import_size = unpack('<II', optional + 120)
    if directory_count > 13 and optional_size >= 224:
        delay_rva, delay_size = unpack('<II', optional + 112 + 13 * 8)
        if delay_rva or delay_size:
            raise ValueError('unexpected PE delay imports')
    sections = []
    for i in range(section_count):
        vs, rva, raw_size, raw = unpack('<IIII', optional + optional_size + i * 40 + 8)
        sections.append((rva, raw_size, raw))

    def offset(rva, size):
        for start, length, raw in sections:
            if start <= rva and rva - start + size <= length:
                pos = raw + rva - start
                if pos + size <= len(data):
                    return pos
        raise ValueError('unmapped PE RVA')

    if not import_rva or import_size < 20:
        raise ValueError('missing PE imports')
    names = []
    for step in range(0, import_size - 19, 20):
        row = unpack('<IIIII', offset(import_rva + step, 20))
        if not any(row):
            return sorted(set(names))
        start = offset(row[3], 1)
        # Windows DLL names are ASCII, NUL terminated. Bound the lookup.
        end = data.find(b'\0', start, min(len(data), start + 512))
        if end < 0:
            raise ValueError('unterminated PE DLL name')
        names.append(data[start:end].decode('ascii').lower())
    raise ValueError('unterminated PE import table')


def check_platform_runtime(footprint, platform_name):
    """Retain the ELF gate and reject version-specific Python/runtime linkage."""
    if platform_name.startswith('linux'):
        return check_minimal_runtime(footprint)
    if platform_name == 'darwin':
        info = footprint.get('macho')
        if not info:
            raise ValueError('minimal runtime check requires Mach-O inspection')
        deps = info['needed']
        if any('libstd' in d.lower() or 'libpython' in d.lower() or
               '/python.framework/' in d.lower() for d in deps):
            raise ValueError(f'unexpected Mach-O dependency: {deps}')
        bad = [s for s in info['dynamic_imports'] if 'rust_eh_personality' in s or
               s.lstrip('_').startswith(('rust_alloc', 'rust_dealloc', 'rust_realloc'))]
        if bad:
            raise ValueError(f'unresolved Rust runtime symbols: {bad}')
    elif platform_name == 'win32':
        info = footprint.get('pe')
        if not info:
            raise ValueError('minimal runtime check requires PE inspection')
        deps = info['needed']
        if 'python3.dll' not in deps or any(('python' in d and d != 'python3.dll') or
                                              'libstd' in d for d in deps):
            raise ValueError(f'expected stable python3.dll only: {deps}')
    else:
        raise ValueError(f'unsupported binary platform {platform_name}')
