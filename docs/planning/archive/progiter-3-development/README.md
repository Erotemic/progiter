# ProgIter 3 development archive

These documents preserve the original M0--M10e planning, implementation reports,
reference solutions, benchmark data, and the milestone-by-milestone changelog.
They are evidence of the development process, not the current API or build
contract. Their relative links to one another remain intact. Commands, paths,
experimental candidates, and limitations are recorded as they existed at the
time; consult the corresponding Git revision to reproduce historical results.
The original green source tree was commit
`0a3305203037e32a3a98c836f3f9aae8320787e3`.

Start with the [current architecture](../../../architecture.md),
[performance report](../../../performance.md), and
[release roadmap](../../roadmap.md). The archived
[development changelog](development-changelog.md) preserves the detailed history
removed from the user-facing changelog. The minimal-runtime Rust reference
JSON is a compact extraction of the uploaded M10c summary and records source
archive and member SHA-256 hashes; it is not a new benchmark run.

The earliest standalone benchmarks now live in `dev/benchmarks/archive/`.
The later experimental kernels, compiler-profile sweeps, and iteration
candidates remain executable at their established paths because the final
comparative evaluation and regression tests still consume them.
