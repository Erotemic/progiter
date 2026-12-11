# Benchmark entry points

See [the performance report](../../docs/performance.md) for the current evidence,
methodology, and release comparison commands. Tools here are developer-only;
no installed ProgIter API depends on them.

| Maintained entry point | Purpose |
| --- | --- |
| `bench_release.py run/show` | M14 explicit-reporting StringIO screening; includes cold imports and traced memory. |
| `bench_defaults.py run/show` | Interleaved actual-default CLI comparison with separate raw stdout/stderr, redirected files and real PTYs; see [evaluation protocol](../../docs/evaluation.md). |
| `agent_campaign.py` | Prepare exact prompts, collect model answers, and explicitly score trusted candidates. |
| `bench_import.py` | Fresh-process package import and manager access costs. |
| `bench_perf.py run/show/compare` | Paired runtime/competitor comparison; use `--no-candidates` for the maintained package comparison. |
| `bench_kernel.py` | Integrated native versus Python/kernel comparison, binary identity and cold/warm measurements. |
| `bench_scheduler.py`, `bench_output_budget.py`, `bench_terminal.py` | Scheduling, output budgets, renderer performance. |
| `llm_usability.py` | Versioned executable evaluation oracles; run trusted candidates only. |
| `check_wheel.py`, `verify_abi3.py` | Distribution validation used by `dev/ci/qualify_native.py`. |
| `build_rust_kernel.py`, `bench_rust_size.py` | Isolated C/Rust build and compiler-profile experiments. |

The maintained Rust build itself is in `native/`; use `uv build --wheel -C
native=rust` or `native/build_inplace.py` for that artifact. The developer
builder also includes older std and high-level PyO3 controls in `rust_kernel/`
and `rust_kernel_core/`. These are **research implementations**, not supported
runtime backends. Their presence does not imply a release commitment. Keep
`iteration_candidates.py`, `build_native_probe.py`, `native/probe.c`, and the
research Rust crates for the final comparison and existing regression tests.
They are not shipped in ordinary wheels or required to import the package.
Reassess their retirement after M14; do not delete them before preserving the
comparison and updating their consumers.

Example stripped C control, and maintained Rust wheel qualification (Linux,
with the appropriate tools and Python interpreters installed):

```bash
out="$HOME/progiter-benchmarks/native-release"
mkdir -p "$out"
python dev/benchmarks/build_rust_kernel.py --implementation c --strip-c \
    --audit --output-dir "$out/c"
python dev/ci/qualify_native.py --implementation rust \
    --output-dir "$out/rust-qualification" --versions 3.10 3.11 3.12 3.13 3.14
wheel=("$out"/rust-qualification/native/*.whl)
python -m zipfile -e "${wheel[0]}" "$out/rust"
python dev/benchmarks/bench_kernel.py --checkout "$out/rust" \
    --baseline "$out/c" --expect current=rust-nostd --expect baseline=c \
    --require-native --require-abi3 --full --shuffle-checkouts \
    --cold-no-site --output "$out/results.json"
```

Use fresh output directories. Native qualification targets and prerequisites
are in [native/README.md](../../native/README.md). Do not interpret a developer
profile build as the published wheel.

The [archive/](archive/) directory contains older standalone benchmarks
superseded by the paired matrix. Their dependencies and assumptions are
historical; use the original revision for reproducing old results.
