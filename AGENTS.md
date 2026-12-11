# Working on ProgIter

Start with [architecture](docs/architecture.md) and the
[active roadmap](docs/planning/roadmap.md). The installed
[quick reference](progiter/quickstart.rst) is the public usage guide; its
Python examples are tested. [Performance](docs/performance.md) and the
[benchmark inventory](dev/benchmarks/README.md) describe measured results and
research tools. The milestone archive is historical evidence, not current
instructions.

## Development

```bash
python -m pip install -e '.[tests,optional]'
python -m pytest -q progiter tests
python -m progiter --examples
ty check ./progiter
uv lock --check
```

For a pure wheel use `uv build --wheel`; for the optional native wheel use
`uv build --wheel -C native=rust` on a candidate native host or `-C native=c` for
reference testing. `native/build_inplace.py --implementation rust` (or `c`)
is the supported in-place helper. See [native/README.md](native/README.md) for
ABI, dependency integrity, safety invariants, and prerequisites. Opt-in
packaging tests require build tooling (`PROGITER_TEST_WHEEL_BUILD=1`) and the
real Rust integration test additionally requires `PROGITER_TEST_RUST_BUILD=1`.

## Keep these invariants

- Compiler-free, dependency-free installation and lazy manager/native imports.
- One Python measuring engine, explicit lifecycle, owner-side rendering;
  no hidden worker thread or duplicate timing/count policy in a renderer.
- All conventional native binaries are `cp310-abi3`; never replace them
  with version-specific binaries. Preserve the pure fallback.
- Test actual observable behavior, including failure and partial consumption.
  Use the fake clock for timing contracts rather than fragile wall-clock tests.
- `pyproject.toml` is the dependency and configuration source. Keep the
  generated `requirements/locks` exports synchronized through
  `dev/refresh_locks.sh`. Xcookie maintains CI templates: configure in
  `tool.xcookie` and regenerate with `xcookie generate`, reviewing the diff.
- Do not regenerate `progiter/__init__.py` with mkinit: lazy exports are
  intentional. Preserve public signatures and alias compatibility.
- Do not publish, change the release version, switch default presentation, or
  add native release targets merely as incidental cleanup. Follow the active
  release plan and record evidence for each gate.
