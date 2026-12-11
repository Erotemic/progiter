# Optional native distribution (M13)

The universal `py3-none-any` wheel and source distribution remain mandatory.
Only conventional CPython receives optional native acceleration. The supported
native artifact contract is one `cp310-abi3` kernel per wheel, with the
independent C implementation used for reference qualification, not publication.
No native artifacts are published by the M13 qualification patch.

## Qualification matrix

The `tool.xcookie.ci_source_checks` declarations generate checks.yml. Each
qualifier builds from an sdist, builds pure and native wheels separately,
checks wheel structure and the stable ABI with abi3audit, and exercises the
same final native binary with each Python version 3.10 through 3.15. uv must
select the platform wheel over the universal wheel without forcing a wheel
filename; the selected binary hash must match the qualified one. Parity tests
run outside the source checkout with Python's debug allocator. Only successful
qualification writes `abi3.json` with `qualification: passed`.

| Candidate | Qualification environment |
| --- | --- |
| Linux glibc x64/ARM64 | Native Ubuntu hosts; raw host wheels for development only |
| manylinux_2_28 x64/ARM64 | Native-architecture PyPA manylinux policy images |
| musllinux_1_2 x64/ARM64 | Native-architecture PyPA musllinux policy images |
| macOS arm64/x64 | Native macOS runners |
| Windows x64 | Native MSVC runner |

Portable Linux wheels are built inside the intended policy image, repaired
with auditwheel, and then tested and audited. The recorded container image
repository digest and final wheel/binary hashes are evidence; the floating
image tags must be pinned to reviewed digests for reproducible release builds.
The repair step may change the binary bytes, so raw build provenance and final
artifact hashes are recorded separately. The ELF/Mach-O/PE checks reject
obvious incorrect runtime linkage; they do not prove complete portability.

For local qualification (requires uv, setuptools, abi3audit, toolchain):

```bash
python dev/ci/qualify_native.py --implementation rust \
    --output-dir wheelhouse/local-rust --versions 3.10 3.11 3.12 3.13 3.14 3.15
# Linux only, Docker and a committed working tree:
bash dev/ci/qualify_linux_container.sh manylinux_2_28 wheelhouse/local-manylinux
```

## Enable publication only after review

Xcookie's optional `ci_artifacts.<key>.publish_wheels` feature routes project
build outputs into the existing root wheelhouse. The build command must run
all project-specific qualification gates, not just compile a wheel. Xcookie
checks identities/tags, rejects raw Linux tags, missing outputs and duplicates,
and merges validated wheels before signing and normal PyPI publication.
It does not independently implement ProgIter's ABI3 or safety qualification.

For example, after approving a manylinux x64 release target, add an explicit
configuration like this (not active in this patch):

```toml
[tool.xcookie.ci_artifacts.rust-manylinux-x64]
name = "Qualified Rust manylinux x64"
runner = "ubuntu-latest"
python_version = "3.10"
build_commands = ["bash dev/ci/qualify_linux_container.sh manylinux_2_28 wheelhouse/qualification/rust-manylinux-x64"]
artifact_paths = ["wheelhouse/qualification/rust-manylinux-x64/qualified/native/*.whl", "wheelhouse/qualification/rust-manylinux-x64/qualified/abi3.json"]
release = true
publish_wheels = true
release_paths = ["wheelhouse/qualification/rust-manylinux-x64/qualified/native/*.whl"]
```

Regenerate with Xcookie. Keep the `purepy` tag: the root wheel is still
universal, and users on unmatched targets retain a compiler-free install.
The C alias `PROGITER_BUILD_NATIVE=1` is unchanged until Rust qualification
and the explicit compatibility decision are complete. Do not enable a target
with incomplete evidence. The GitLab renderer does not support this wheel
routing feature yet.

Before approving the release configuration, review the actual CI logs and
artifacts, check the oldest supported platform runtime (including macOS
minimum deployment tags/dependencies and Windows CRT dependencies), perform
sanitizer and subinterpreter checks, review all dependency and Rust toolchain
license obligations, and compare final-wheel performance. The M10c Linux
results do not qualify new platforms. Native publication is nonblocking for a
pure-only 3.0 release. No version bump or publication is part of M13.
