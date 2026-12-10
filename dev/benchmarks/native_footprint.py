"""Describe a local native binary without loading or executing it.

Compressed size is a reproducible DEFLATE proxy for wheel payload size, not
an estimate of total wheel size or resident memory. ELF inspection is optional.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import shutil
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
    result['elf'] = {
        'sections': rows, 'section_bytes_by_category': categories,
        'headers_padding_unattributed_bytes': len(data) - sum(categories.values()),
        'needed': re.findall(r'\(NEEDED\).*?\[(.*?)\]', dynamic),
        'dynamic_symbol_count': sum(bool(re.match(r'^\s*\d+:', line)) for line in symbols.splitlines()),
    }
    return result
