#!/usr/bin/env bash
# Build and qualify one portable wheel inside the official policy environment.
# Run on the native architecture; no QEMU/cross-compilation.
set -euo pipefail
cd "$(dirname "$0")/../.."
policy="${1:?manylinux_2_28 or musllinux_1_2}"
out="${2:?new output directory}"
case "$policy" in manylinux_2_28|musllinux_1_2) ;; *) exit 2 ;; esac
arch=$(uname -m)
case "$arch" in x86_64|aarch64) ;; *) echo "Unsupported host: $arch" >&2; exit 2 ;; esac
# CI builds committed source, never silently includes local modifications.
git diff --quiet HEAD -- || { echo 'Commit tracked changes before qualification' >&2; exit 1; }
mkdir -p "$(dirname "$out")"
mkdir "$out"
out=$(cd "$out" && pwd)
image="quay.io/pypa/${policy}_${arch}"
source=$(mktemp -d)
trap 'rm -rf "$source"' EXIT
git archive HEAD | tar -xf - -C "$source"
docker pull "$image"
docker image inspect "$image" --format '{{json .RepoDigests}}' > "$out/image-digests.json"
docker run --rm -v "$source:/input:ro" -v "$out:/output" "$image" \
    /bin/bash -euo pipefail -c '
    cp -a /input /tmp/progiter
    cd /tmp/progiter
    export CARGO_HOME=/tmp/cargo RUSTUP_HOME=/tmp/rustup
    curl --proto "=https" --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain 1.100.0
    export PATH="$CARGO_HOME/bin:/opt/python/cp310-cp310/bin:$PATH"
    export RUSTUP_TOOLCHAIN=1.100.0
    python -m pip install "setuptools>=77,<83" uv abi3audit auditwheel
    rustc -Vv
    pyargs=()
    for minor in 10 11 12 13 14 15; do
        py="/opt/python/cp3${minor}-cp3${minor}/bin/python"
        test -x "$py" || { echo "Missing interpreter: $py" >&2; exit 1; }
        pyargs+=(--python-executable "$py")
    done
    python dev/ci/qualify_native.py --implementation rust --output-dir /output/qualified \
        --repair-linux "$1" "${pyargs[@]}"
    ' bash "$policy"
