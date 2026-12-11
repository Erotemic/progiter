# M6: Bounded adaptive scheduling and performance

Status: initial implementation. Baseline: 189877a61b0b with the M4 and M5
incremental overlays. No new mandatory dependencies or background threads.

## Contract and policy

The old `homogeneous='auto'` selected a fast or slow path from the first five
items. After fast startup its next measurement could be thousands of items
away; one slow phase could pass without a report. A slow startup also left
subsequent fast work stuck measuring every item.

The new auto mode chooses a single iterator loop. At count checkpoints it
reads the monotonic clock. A bounded gap grows by a factor of two when the
previous probe interval is below half the target, and shrinks immediately
when the interval exceeds the target (estimated gap from observed count/time).
The probe target is one quarter of `time_thresh`. A statistical sample is
recorded at this cadence or when a display is due; cheap intervening probes do
not allocate a Measurement or recompute ETA. Rendering and the log/JSONL
emission policy remain separate. The first automatic display is still
eligible without waiting for the entire display interval. `time_thresh=0`
selects eager probing in auto mode.

`max_probe_items` defaults to 16; explicit argument > manager defaults >
`PROGITER_MAX_PROBE_ITEMS` > library default. This is an item-gap bound for
normal sequential consumption, including count corrections through `n` and
manual updates (which themselves observe the clock). It is not a guarantee of
elapsed seconds. A source iterator or loop body can block indefinitely, and
one expensive iteration can itself exceed the display interval. No time-based
polling thread is introduced. Explicit `homogeneous=True` retains unbounded
adaptive gaps, `homogeneous=False` takes a statistical sample every resumed
item, and `adjust=False` retains fixed-frequency sampling. The old
`rel_adjust_limit` applies to explicit homogeneous adjustment, not the new
auto probe policy. `freq` in auto mode is the current count gap between clock
probes, not the gap between rendered records. Reset restores initial frequency
and clears probe anchors; begin clamps auto frequency to the configured cap.

Manual updates retain immediate statistical observations. Zero-count updates
advance observation elapsed time in all modes without changing rate history.
Fresh snapshots still do not change scheduling. The public event schema is
unchanged. Rate and ETA can remain stale until the next statistical sample.
The count-at-yield, termination, and disabled pass-through contracts remain.

## Reproducible experiments

From the checkout root, using a clean environment:

```bash
python dev/benchmarks/bench_scheduler.py --checkout /path/to/m5
python dev/benchmarks/bench_scheduler.py
python dev/benchmarks/bench_scheduler.py --runtime --items 200000 --repeat 5 --checkout /path/to/m5
python dev/benchmarks/bench_scheduler.py --runtime --items 200000 --repeat 5
```

The raw results (including all replicate timings and per-workload estimator
coverage) are in `progiter_3_scheduler_benchmarks.json`. CPython 3.13.5,
x86-64 Linux. Runtime measures empty loops and subtracts the median bare-loop
cost. Cases are randomized with a fixed seed, with one warmup. The full
million-item sweep was not completed; the recorded matched sweep uses 200,000
items and five repetitions. These are preliminary single-machine results.

| Mode | M5 overhead ns/item | M6 overhead ns/item |
| --- | ---: | ---: |
| Auto default | 84.78 | 89.69 |
| Explicit homogeneous | 83.92 | 68.52 |
| Explicit per-item | 1562.54 | 1272.92 |

The modest auto-mode overhead increase is the price of bounded clock probes.
Explicit homogeneous and per-item modes have lower measured overhead. The
fast-loop cost is not yet the roadmap's 25 ns target. The disabled path still
returns `iter(iterable)` without measurement; its small measured differences
are benchmark noise, not a measured per-item cost of the implementation.

The fake-clock abrupt workload consists of 128 one-microsecond items, 64
one-second items, and 128 one-microsecond items. M5's first display in the slow
phase is the terminal record (~64 seconds after the phase starts). M6's first
report in that phase is after 14 seconds with the default 16-item cap. M6
then adapts down to a one-item gap. Cap sweep:

| Cap | Empty-loop ns/item overhead | First slow-phase display (s) |
| --- | ---: | ---: |
| 1 | 342.46 | 2 |
| 4 | 141.67 | 2 |
| 8 | 106.09 | 6 |
| 16 | 88.31 | 14 |
| 32 | 74.35 | 30 |
| 64 | 71.05 | 62 |

The 16-item default is an engineering compromise, not an optimal constant for
all workloads. Phase alignment matters: in the longer multiphase simulation,
M5 happens to report its first slow phase sooner (6 s vs 14 s), but its maximum
latency beyond the first eligible cooperative opportunity is 62 s vs 12 s.
For a steady 4,000-item workload at 10 ms/item, M5 takes 4,000 statistical
samples; M6 takes 78. For an intentionally blocked 20-second item, neither
policy can observe while blocked; cooperative overshoot excludes the time
spent waiting for that first opportunity.

## Rate estimator investigation

Replay cumulative, rolling and time-aware EMA rates (time constants 2, 8 and
32 seconds) on identical real sample traces from the simulator. At spaced
checkpoints, compute each predicted remaining duration from the completed
body count; compare to the known remaining sum of costs, only used for
scoring. Report absolute error in seconds, coverage and rate bias. This is a
prediction benchmark, not a guarantee about unknown future work.

| Workload | Rolling MAE s | Cumulative MAE s | EMA 2 s MAE s |
| --- | ---: | ---: | ---: |
| Steady | 0.00 | 0.00 | 0.00 |
| Noisy | 0.75 | 0.75 | 2.01 |
| Accelerating | 36.73 | 39.49 | 28.14 |
| Decelerating | 38.55 | 39.68 | 31.68 |
| Bursty | 15.84 | 15.84 | 18.37 |
| Abrupt | 39.65 | 39.65 | 68.86 |
| Multiphase | 72.20 | 72.32 | 1290.37 |

EMA helps some gradual changes but can be very optimistic when high-rate
bursts dominate an estimate. No estimator reliably predicts future phase
changes from samples alone. Keep existing rolling/cumulative semantics and
avoid introducing a new public estimator selector based on this small corpus.
Sampling at a different cadence changes the effective time span of a rolling
window; this is an intentional consequence of the decoupled scheduler.
`eta_window=1` now means the last interval (requires two samples). Existing
nonpositive/None windows continue to select cumulative throughput.

## Remaining work

- Evaluate broader runtime workloads and matched competitor refresh policies,
  Python versions, memory/allocation cost, and repeated interleaved runs.
- Improve steady fast-path performance toward the roadmap target without
  relaxing lifecycle and count observability; investigate optional native
  acceleration in M9. No C/Rust build changes here.
- Study alternative estimators on real traces with held-out workloads before
  exposing new public choices. A time-aware estimator might smooth *cost per
  item* rather than rate; that has not been implemented here.
- High-fanout log coalescing, concurrency, background heartbeats and executor
  integration remain separate work. No change to default rendering mode or
  event schema. M7 should establish composition and concurrency semantics
  before introducing threads, process reporters or async adapters.
