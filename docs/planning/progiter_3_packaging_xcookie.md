# M10e: Pyproject-only packaging and Xcookie ownership

## Decisions

- `pyproject.toml` is the only authoritative package metadata and backend entry
  point. No root `setup.py`. `MANIFEST.in` still enumerates native sdist inputs
  because setuptools must include sources outside the importable package.
  PEP 621 dependencies/extras now live in pyproject, preserving the existing
  declarations. Legacy requirements files remain for older scripts; Xcookie
  should stop generating them (`use_pyproject_requirements=true`).
- The local PEP 517 adapter delegates setuptools metadata, artifact assembly,
  tags and RECORD; conditional extension selection is the only custom build
  logic. It uses the private `_BuildMetaBackend.run_setup` hook, so build-time
  setuptools is constrained to >=77,<83 until tested against future versions.
  This is an explicit maintenance cost, not a runtime dependency. Alternative
  build backends can be considered separately if this becomes a burden.
- `-C native=none/c/rust` overrides `PROGITER_BUILD_NATIVE`. Unset or `0` means
  pure; `1` retains the existing C alias. Source distributions always contain
  all source inputs; native builds fail explicitly rather than fall back.
- Developer in-place builds use `python native/build_inplace.py --implementation
  rust` (or `c`) to build and smoke-test a wheel before replacing the local
  extension. Pure editable builds remain supported, native editable builds are
  rejected with actionable guidance.
- Xcookie's `purepy` release policy remains in place while portable native
  wheels are being qualified. Its `ci_source_checks` now declare all native
  validation jobs. The Xcookie enhancement adds artifact outputs and manual
  dispatch for checks, not release publication. This preserves the established
  release workflow order. Both the C reference and Rust qualification build
  once from sdist and test the identical artifact across Python 3.10--3.14.
- Linux Rust only until the remaining platform/linker and licensing work is
  complete. C reference validation also runs on macOS and Windows. Native jobs
  now run on main pushes, pull requests, and manual dispatch, not only manually.

## Regeneration

Apply the accompanying Xcookie patch first, install the local Xcookie checkout
in a developer environment, then use Xcookie for template regeneration. From ProgIter, run these scoped commands with interactive review:

```bash
xcookie generate --repodir=. --only-generate=pyproject.toml --regen=pyproject.toml
xcookie generate --repodir=. --only-generate='.github/workflows/*' --regen='.github/workflows/*'
```

Review changes to metadata and requirements before refreshing `uv.lock` and
requirements lock exports. Do not reintroduce setup.py or native-ci.yml.

## Validation limitations

The source-check workflow is generated using Xcookie's actual renderer and
parsed configuration. The full Xcookie CLI and lock resolution require missing
third-party dependencies in the local sandbox; regenerate the other templates
with the patched Xcookie checkout on the developer machine. Rust compilation,
ABI auditing and cross-platform qualification must run in that environment/CI.
No release or publication was performed.
