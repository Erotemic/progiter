# ProgIter performance: evidence and reproduction

## Measured native footprint

The M10c experiment used conventional CPython 3.13.13 and Rust 1.100.0 on a
Linux x86-64 Intel Core i9-11900K reference machine. All candidates used the
same raw iteration algorithm; the C control was stripped. The selected
speed-profile no_std result is shown alongside the earlier std control and
size-profile variants.

| Implementation | Binary bytes | Compressed bytes (DEFLATE) | Extension import (us) | Median per-cell overhead / C |
| --- | ---: | ---: | ---: | ---: |
| Stripped C | 23,680 | 6,451 | 165.835 | 1.000 |
| Rust FFI, fat LTO, std | 280,608 | 140,480 | 304.586 | 0.928 |
| Rust no_std, speed | 13,872 | 5,288 | 165.066 | 0.923 |
| Rust no_std, size-s | 12,896 | 4,960 | 164.787 | 0.966 |
| Rust no_std, size-z | 12,768 | 4,997 | 155.512 | 0.915 |

These are historical experimental measurements, not a claim about a future
release candidate or every workload. Ratios compare paired per-item overhead
against a bare loop across 18 workload cells; ratios of medians are screening
evidence, not formal equivalence bounds. Native loading is separate from
package import and total wheel size. Compressed sizes describe the binary
payload, not the wheel. The speed-profile result was selected for consistent
iteration performance with a small footprint. It passed 74 behavioral parity
tests, strict ABI3 auditing and same-binary tests on Python 3.10--3.14.
The maintained wheel was subsequently qualified in the green CI run
[48684792643](https://github.com/Erotemic/progiter/actions/runs/48684792643).
A new matched final performance run remains an M14 gate.

The [M10c extracted result](planning/archive/progiter-3-development/progiter_3_rust_nostd_reference.json)
records the uploaded archive and summary hashes and exact selected measurements.
Earlier baseline, scheduler, log volume, import, and kernel reference reports
are preserved in the [development archive](planning/archive/progiter-3-development/README.md).
Do not combine incompatible workloads, different interpreter versions, or
unstripped/stripped binary sizes into a single speedup claim.

## Reproduce on a checkout

Run from the repository root, with benchmark-affecting `PROGITER_*`
environment settings unset. Store output outside the source tree. For
competitor measurements, install the optional libraries in the benchmark
environment and record their versions. Prefer a stable CPU configuration;
repeat and inspect sample variation.

```bash
out="$HOME/progiter-benchmarks/release-candidate"
mkdir -p "$out"
python dev/benchmarks/bench_import.py --output "$out/import.json"
python dev/benchmarks/bench_perf.py run --full --no-candidates \
    --output "$out/iteration.json"
python dev/benchmarks/bench_scheduler.py --runtime > "$out/scheduler.json"
python dev/benchmarks/bench_output_budget.py --compact > "$out/output.json"
python dev/benchmarks/bench_terminal.py > "$out/terminal.json"
python dev/benchmarks/llm_usability.py self-test > "$out/reference-oracles.json"
```

For historical checkout comparisons, use the same harness with `--checkout`
and `bench_perf.py compare before.json after.json`. Confirm historical API
compatibility with the requested workload first; a 3.x-specific case may not
exist in a 2.x checkout. The harness warns about differing settings, and
competitors can use different refresh policies. Record what actually ran.
The reference-oracle self-test validates the evaluation fixture, not model
performance. Candidate execution is not a sandbox: only use trusted code or
an appropriately isolated environment for model-generated candidates.

For native measurements, build audited C and Rust candidates in isolated
checkouts as described in [the benchmark inventory](../dev/benchmarks/README.md).
For a publication decision, prefer the actual wheel extracted from a qualified
sdist build and ensure `--expect`, `--require-native` and `--require-abi3` are
used so a fallback cannot be mistaken for native timing. Record binary hashes,
compiler profile, import latency, and platform alongside the workload data.

## Remaining comparative evaluation

The [M14 evaluation protocol](evaluation.md) and `bench_release.py` compare the final release candidate to the pre-overhaul tree and
released 2.0, the pure Python/Rust/C paths, tqdm, and Rich. Compare overhead,
startup, memory, output bytes/records, and estimator responsiveness separately.
Preserve both raw observations and compact summaries; an isolated microbenchmark
is not proof of an end-to-end performance advantage. The reference-oracle and screening runs are not actual model usability scores or final release performance claims. The full reference-machine campaign remains outstanding.
