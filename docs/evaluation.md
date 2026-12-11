# M14: release evaluation protocol

Use the same interpreter, machine, wheel inputs and benchmark parameters for
all compared implementations. This is a developer-only campaign; no model,
benchmark package or compiler becomes a ProgIter runtime dependency.

## Performance

Run from the checkout to be evaluated. The historical references are the
released `v2.0.0` tag and `adab5fb43922` (the pre-overhaul development baseline).
Use an actual qualified Rust wheel from the target platform, not a different
research build. The independent C wheel is a control, not a publication choice.

```bash
out="$HOME/progiter-benchmarks/$(hostname)-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$out"/{v2,pre,pure,c}
git archive v2.0.0 | tar -x -C "$out/v2"
git archive adab5fb43922 | tar -x -C "$out/pre"
uv build --wheel -C native=none --out-dir "$out/pure"
uv build --wheel -C native=c --out-dir "$out/c"
# Install benchmark competitors in your development environment, not in ProgIter:
uv pip install tqdm rich
# Set rust_wheel to the actual qualified wheel for this machine, or omit its
# --artifact argument if that target is not yet qualified.
python dev/benchmarks/bench_release.py run \
    --artifact "v2:historical=$out/v2" \
    --artifact "pre:historical=$out/pre" \
    --artifact "pure:python=$(echo "$out"/pure/*.whl)" \
    --artifact "c:c=$(echo "$out"/c/*.whl)" \
    --artifact "rust:rust-nostd=$rust_wheel" \
    --competitor tqdm --competitor rich \
    --items 1000000 --repeat 9 --cold-repeat 7 \
    --output "$out/release.json"
```

The report stores all paired trials, randomized variant/cell/pair order,
input identity and selected native kernel, wheel and binary hashes, versions,
import and first-use distributions, and captured text counts. Wrapper
construction and iteration are timed together; input construction is not.
Source creation, exact parity checks and memory tracing are outside timings.
Memory is peak traced Python allocation (including retained captured text),
not RSS or a measurement of all native allocations. Fresh-process import
measurements time usable entry points with ordinary site initialization;
process launch is excluded. At 128 items native loading is intentionally
bypassed. A requested large native workload that selects Python fails.

The output is a StringIO capture with known totals and library defaults;
refresh policies differ, and the variant batches run in separate processes.
Short tasks cannot establish a long-running output-volume advantage. Pairing
reduces some variance but does not establish formal statistical equivalence.
Use the existing phase-change simulator and output-budget tools separately:

```bash
python dev/benchmarks/bench_scheduler.py --runtime > "$out/scheduler.json"
python dev/benchmarks/bench_output_budget.py --compact > "$out/output.json"
python dev/benchmarks/bench_terminal.py > "$out/terminal.json"
python dev/benchmarks/bench_release.py show "$out/release.json"
```

For a quick screening pass use `--items 20000 --repeat 3 --cold-repeat 2
--source range generator`. Do not infer universal speedups from that run.
Record CPU affinity/frequency policy, Python version, compiler flags and
other workload conditions when interpreting the reference-machine report.

## Default-service competitor comparison

`bench_defaults.py` complements, rather than replaces, `bench_release.py`.
It times canonical iterator construction, consumption and cleanup, using each
library's actual default CLI output policy. The existing `bench_release.py`
known-total StringIO workload remains a distinct, explicitly reporting screen.
No claim of equal refresh, lifecycle, or output quality follows from the
new default comparison. Progressbar2 4.7.1 is pinned to the source underlying
its advertised benchmark; its public shortcut selects the lean renderer and
its actual iterator type is checked at first yield, including every timed
pair. The `progressbar2` variant refuses environments with `speedups`
installed; the `progressbar2-fast` variant refuses a fallback or an
uncompiled accelerator. Do not use `PROGRESSBAR_DISABLE_FASTPATH` to obtain
the pure result: that changes the renderer and the integer update gate too.

Example setup on the primary quiet Linux host (same interpreter build for
all environments; all dependencies remain developer-only):

```bash
out="$HOME/progiter-benchmarks/defaults-$(hostname)-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$out"/{v2,pre,pure,c,locks}
py="$(command -v python)"
git archive v2.0.0 | tar -x -C "$out/v2"
git archive adab5fb43922 | tar -x -C "$out/pre"
uv build --wheel -C native=none --out-dir "$out/pure"
uv build --wheel -C native=c --out-dir "$out/c"
printf '%s\n' tqdm rich alive-progress click progress fastprogress > "$out/locks/general.in"
printf '%s\n' 'progressbar2==4.7.1' > "$out/locks/pb2.in"
printf '%s\n' 'progressbar2[fast]==4.7.1' > "$out/locks/pb2-fast.in"
for env in general pb2 pb2-fast; do
    uv venv --python "$py" "$out/$env"
    uv pip compile --generate-hashes --python "$out/$env/bin/python" \
        "$out/locks/$env.in" -o "$out/locks/$env.txt"
    uv pip sync --require-hashes --python "$out/$env/bin/python" "$out/locks/$env.txt"
done
```

Review the resolved versions (including `speedups`) and archive the lockfiles
and exact downloaded wheel/sdist files and hashes for release measurements.
`uv pip sync` must not install `speedups` in the pure Progressbar2 environment.
If an adapter cannot execute a pinned library/version, preserve its failed
trial diagnostics, repair the adapter or document the unsupported cell;
never silently replace that implementation with a fallback. For the independent
Rust variant set `rust_wheel` to the actual reviewed qualification wheel for
this host, not the C reference or an old research binary.

```bash
extra=()
if [[ -n "${rust_wheel:-}" ]]; then
    extra+=(--artifact "rust:rust-nostd=$rust_wheel")
fi
for session in 1 2 3; do
    python dev/benchmarks/bench_defaults.py run \
        --artifact "v2:historical=$out/v2" \
        --artifact "pre:historical=$out/pre" \
        --artifact "pure:python=$(echo "$out"/pure/*.whl)" \
        --artifact "c:c=$(echo "$out"/c/*.whl)" "${extra[@]}" \
        --competitor progressbar2 --competitor-python "progressbar2=$out/pb2/bin/python" \
        --competitor progressbar2-fast --competitor-python "progressbar2-fast=$out/pb2-fast/bin/python" \
        --competitor tqdm --competitor-python "tqdm=$out/general/bin/python" \
        --competitor rich --competitor-python "rich=$out/general/bin/python" \
        --competitor alive-progress --competitor-python "alive-progress=$out/general/bin/python" \
        --competitor click --competitor-python "click=$out/general/bin/python" \
        --competitor progress --competitor-python "progress=$out/general/bin/python" \
        --competitor fastprogress --competitor-python "fastprogress=$out/general/bin/python" \
        --sink file pty --source range list --body empty arithmetic \
        --items 1000000 --rounds 9 --warmup 1 --seed "$((42 + session))" \
        --output "$out/defaults-$session"
done
```

Run a small screen first (e.g. 20,000 items, one round, range/empty). The
controller validates exact order and length in separate untimed workers, then
interleaves all variant/cell pairs in randomized rounds. Each timed pair
runs in a fresh process with its selected interpreter and randomized
bare/wrapped order; `--warmup 1` runs one untimed pair in that process, and
`--warmup 0` includes first-use initialization. Native selection is checked
at the first yield, outside the measured interval. Wall and process CPU time
include construction and scope cleanup; imports, input construction, warmup,
and selection checks are excluded. There is no per-item adapter wrapper.

Both streams are redirected to distinct files or to distinct 80x24 PTYs
continuously drained by controller-side threads (the controller CPU is not
included in worker CPU time). The PTY is a real TTY, not a terminal emulator.
PTY line discipline can expand newline bytes. Output bytes, CR/LF, escapes,
non-whitespace bytes and raw SHA-256 are recorded separately for both streams.
The raw files retain startup/warmup output and a binary boundary marker;
reported capture metrics begin after the marker and include any shutdown
output. Inspect the raw files before interpreting nonzero bytes as useful
progress (e.g. Click can emit only a newline in a redirected file). Counts
of active Python threads before/after are not a peak-thread measurement.
Package versions and actual native binary hashes are recorded per trial.
`report.json` is written only on successful completion; partial raw trial
results and failures remain in the output directory. Use a new directory
for reruns. Disk use can be large for libraries that redraw frequently.

The first default-service track covers known-size range/list, not genuinely
unknown totals, manual updates, long-running ETA/freshness or matched
observation service. It does not replace cold-import, memory, scheduler or
output-budget measurements. The newly added adapter cases for optional
packages must be tested against installed packages before using their results.
Reproduce the upstream Progressbar2 benchmark separately by checking out
`a4aba25bb37f3fd35573ab1426f26defb5aa374f` of
`https://github.com/wolph/python-progressbar`, installing its benchmark-only
requirements in a clean environment, and running `python benchmarks/bench.py`
without modification; preserve its source, dependencies and raw output. Its
pure case uses a targeted private accelerator override within its own suite;
ours uses separate environments. Neither is a comparison at equivalent
clock-observation semantics. See the [competitive evaluation plan](planning/competitive_evaluation.md)
for remaining workload and matched-service closure.

## Coding-agent conformance

The existing v4 corpus contains 13 executable tasks, of which eight are
held-out. The campaign driver records exact prompts and model configuration,
collects raw responses, and scores against the same deterministic oracles.
`name`, `basic`, and `guide` are separate documentation conditions. They do
not measure library choice/adoption. The fixture is not a security sandbox.

```bash
python dev/benchmarks/llm_usability.py self-test > "$out/reference-oracles.json"
python dev/benchmarks/agent_campaign.py prepare "$out/agent-run" \
    --model 'exact-model-identifier' --config '{"temperature":0,"seed":42}' \
    --condition name basic guide --repeat 3
# Supply a runner command appropriate for your local model service. It must
# read the full prompt on stdin and emit the raw answer (only) on stdout.
python dev/benchmarks/agent_campaign.py collect "$out/agent-run" -- /path/to/model-runner
# Review the raw responses first. Run this only in a disposable environment
# without credentials or sensitive filesystem/network access for untrusted code.
python dev/benchmarks/agent_campaign.py score "$out/agent-run" --execute-trusted
```

The configuration JSON is a provenance declaration, not a way to configure
an arbitrary runner. Record the real inference settings and exact model ID;
never store secrets. Use a fresh campaign directory for another model or
configuration. The collector preserves stdout/stderr, errors, timings and
response hashes; reruns skip already recorded answers. It does not execute
answers. Scoring accepts bare Python or one unambiguous fenced Python block,
retains extracted source, and reports planned, attempted and passed tasks by
split and condition. Missing answers and failed collection are not successes.
Run the scoring step with the same corpus and guide revision as preparation.
Reference solutions establish oracle validity only. Report actual model
results separately, and keep held-out results separate from development
results. Open-choice adoption and cross-library agent comparisons are separate
future evaluation questions rather than claims supported by this corpus.
