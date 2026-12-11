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
