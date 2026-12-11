# ProgIter: verified nonintrusive instrumentation

Status: revised proposed research and engineering campaign, 2026-12-11.
Baseline: ProgIter 3.0 development snapshot `65bcaad3a372`; additive to the
[release roadmap](roadmap.md) and the release-closure overlay. No proof or
implementation qualification is implied by this document.

## 1. Objective and order of priorities

ProgIter is a production instrumentation library, not an isolated textbook
algorithm. Users should be able to add a progress wrapper to a program without
having to trust that the author (human or coding agent) happened not to add
unrelated behavior. We want independently checkable evidence about what the
instrumentation can do, how much work it can introduce, and what it cannot do.

The motivating use case is agent-authored code. An implementing agent should
be able to deliver code and a certificate against a contract owned by the
maintainer. A separate verifier should check the certificate without trusting
that agent's explanation or competence. The agent may be a smaller model.

Prioritize two distinct obligations, in this order:

1. **Nonintrusiveness / negative contract (NI):** the instrumentation cannot
   perform unauthorized effects, inspect or disclose item contents, retain an
   unbounded history, or introduce unbounded internal work per step, within a
   stated execution model and assumptions. Also prevent instrumentation from
   changing unrelated application state or invoking application code through
   unexpected interfaces. This is the first certificate.
2. **Functional correctness / positive contract (FC):** the instrumentation
   does what we intended: accounting, iteration transparency, sampling
   guarantees, lifecycle, progress reporting, and estimates. This is a separate
   certificate, built on the first. Do not let an ETA proof substitute for NI.

"No misalignment" is the motivation, not the public theorem. A safety policy
covers specific bad behaviors; it cannot establish the absence of every
conceivable malicious action, guarantee all human intentions, or prove an
arbitrary program safe to run. A useless wrapper that does nothing may satisfy
some NI clauses while failing FC. Conversely, correct output does not imply NI.

**Lean 4 is the first-class specification, proof, and certificate environment.**
Use its kernel as the primary proof authority. Compare a Lean reference,
Lean production-source checking, Nagini on Python, and Rust/Aeneas with
operational cost semantics. Nagini is an independent verification experiment,
not a replacement for the Lean proof standard.

**Preserve the fast production implementations.** Do not refactor, slow down,
or annotate shipped code merely to satisfy a verifier. Prefer development-only
annotation overlays and deliberately simple reference implementations. A
reference can be much slower than the production implementation; clarity,
small trusted boundaries and ease of proving properties are its purpose.
The reference is not a new supported runtime backend. No Lean, Java, Rust
verification toolchain, or new runtime dependency for ordinary installation.
Production changes, if later warranted by measured evidence, require separate
maintainer approval and performance/compatibility qualification.

Keep three deliverables distinct: (1) a checked negative contract for an
identified reference or implementation; (2) evidence of correspondence to the
fast implementation, from trace tests up to formal refinement; (3) an
independently reproducible binding to the relevant shipped source/artifact.
A useful result need not complete all three. An unverified correspondence
reduces uncertainty only to the extent that it actually checks relevant
behaviors; it does not turn a reference proof into a production guarantee.

This is a finite experimental campaign alongside M12--M15, not a new mandatory
3.0 release blocker unless the maintainer explicitly changes the release
policy. The verification gate becomes mandatory for a *claim* once we make
that claim. Shipping a wheel and claiming that wheel is verified are separate
decisions.

## 2. Scope, threat model, and authority

### Initial target: NI-PY-1 and comparable reference profiles

NI-PY-1 names the initial *production* profile, not the first proof that must
succeed. A Lean, Nagini or Rust reference can implement the same external
protocol and policy under its own representation and declared assumptions.
Use distinct profile IDs (e.g. `NI-REF-1`, `NI-NAG-REF-1`, `NI-RUST-REF-1`),
state which budget belongs to which implementation, and map each reference
operation to the corresponding production phase. A reference operating on
integer clock ticks or bounded integers does not cover arbitrary Python
floats or unbounded counts without a checked range/representation relation.

Start with a pure-Python wheel or source installation, exact `ProgIter` class,
ordinary synchronous `ProgIter(iterable)` use, default automatic scheduling,
no custom hooks, and one task owned by one thread. Cover both `mode='silent'`
(measuring) and the non-TTY default log path incrementally; then terminal mode.
`enabled=False` is a separate pass-through profile, not the same as silent.
Initially force the pure backend with `PROGITER_DISABLE_NATIVE=1` and verify
which backend actually ran. A pure wheel alone is not evidence that an ambient
installation cannot provide an extension.

Specify constructor, first advance, steady-state advances, exhaustion, close,
exceptions and abandonment separately. State whether the wrapper is already
initialized and imports are warm. Do not label the whole public call path
verified when only a helper or a warm-loop fragment was proved. Cover every
branch reachable in a claimed profile; excluded branches must be ruled out by
preconditions or verified guards, not quietly omitted.

Assume a supported interpreter and standard-library implementation, ordinary
built-in primitives, exact scalar types within the profile, stable globals and
module bindings, and no hostile interpreter modification, tracing, monkey
patching, or subclass overrides. The application owns the source iterable and
output destination. For the first profile, use trusted standard streams and a
standard clock. Explicitly distinguish trusted external effects from internal
ProgIter effects. An arbitrary Python object can execute code through `__iter__`,
`__next__`, `__len__`, `__length_hint__`, `__str__`, `__format__`, comparison,
attribute access, finalizers, codecs, stream methods, and other hooks. A user
may already have installed a hostile import hook, logging handler or callback.
A theorem about the wrapper is not a sandbox for those objects.

The source may be arbitrary and expensive: prove bounds on wrapper-controlled
calls and on behavior between calls, treating the source as an external
capability. Start with a nonreentrant frame condition; separately model errors,
then reentrant source calls, destruction/finalizers and callback effects. If a
profile requires an assumption that the source cannot modify the task or its
configuration, state it in the theorem and public profile. Do not assume that
all of ProgIter's effects are authorized as a way of proving authorization.

### Capability policy to approve before proving it

Use a positive allowlist, with phase and object identity where applicable.
Default deny for any missing, unknown, or indirect capability. No wildcard
"standard library" permission. Proposed policy (not an assertion that the
current implementation satisfies it):

| Capability | Ordinary synchronous profile | Other profiles / obligations |
| --- | --- | --- |
| Source | `iter` / protocol-equivalent acquisition; at most one underlying advance per wrapper advance; optional bounded number of length queries at setup | Source owns effects and timing; no speculative prefetch. Count actual `iter` calls including generator/for semantics. |
| Clock | Read the authorized monotonic timer; bound call count per phase | Custom timer / wall-clock formatting are separate capabilities. |
| Output | Write and flush only the designated stream; default stdout | Explicit caller stream, including a file or network-backed stream, is delegated authority, not independent filesystem/network access. |
| Terminal | Query TTY/encoding and width of the designated stream; allowed control sequences only | Validate the descriptor and terminal text policy; no raw control injection from labels. |
| Environment | Read an explicit set of ProgIter settings and terminal configuration keys | No environment enumeration, mutation, secret lookup, or disclosure. Bound parsing by input sizes. |
| Import / loader | Approved modules during explicitly specified loading phases | Cold vs warm profiles, lazy imports and warning paths; no arbitrary module loading or runtime code generation. |
| Entropy | None in initial ordinary profile | Structured task/run IDs may use UUID randomness; declare entropy as a separate permission. |
| Callbacks | Source protocol and ordinary stream/timer contracts only | Event sink, extra, subclass hooks, codecs, callbacks and metadata protocol need explicit models. |
| Files / network | No independent path open/read/write/list/delete, connection or socket | No exception for innocuously named helpers; imports and explicitly delegated output must be identified separately. |
| Processes / threads | No spawning, background workers, or background refresh | Explicit executor APIs intentionally have broader capabilities. |
| Application state | Mutate only owned progress state; no unrelated globals, source object mutation except authorized protocol, signal or logging configuration changes | Inventory module caches; native loader mutates `_native`, so model approved cache updates when in scope. |
| Memory / CPU | Bounded wrapper-owned resources under named input parameters | Interpreter, allocator, external calls, rendering configuration and native memory model below. |

Distinguish *requesting* an effect from the effect actually performed by a
trusted platform primitive. For instance, a `write` can block, raise, or call
application code; a file-like object can write anywhere. `sys.stdout` can be
replaced. A process-level no-file-access claim is false for many applications
and even for some interpreter startup paths. The goal is to rule out independent
ProgIter-originated access and unintended delegation. An OS confinement test
can additionally exercise an isolated wrapper on a controlled benign source.

### Baseline evidence and known boundaries

These are source observations, not verified properties. Confirm against the
exact implementation revision selected for each experiment.

| Production code | Relevance |
| --- | --- |
| `progiter/progiter.py: _iterate`, `_aiterate`, `__iter__` | Generator resume semantics, exact-state fast branch, slow and subclass branches, native delegation, exception/finally cleanup; first/last advance are distinct. |
| `progiter/_kernel.py: PythonState`, `native_kernel` | Three hot-state slots; optional native selection, environment check, lazy import, module cache and warning branches. |
| `progiter/progiter.py: begin`, `_reset_internals`, `_infer_length` | Configuration, potentially external length queries, initial output/clock, bounded deque after begin, cold initialization cost. |
| `progiter/progiter.py: _auto_probe`, `_schedule_auto_probe`, `_measure_time`, `_frequency_probe`, `_slow_path_step_body` | Ordinary adaptive default caps probe gaps at 16 unless configured otherwise; actual scheduling is Python. Clock reads and sample/report paths need separate bounds. The cap is not a wall-clock deadline. |
| `progiter/progiter.py: _finish`, `_finish_after_exception`, `_render_message`, `_tryflush`, `_write` | Final reporting, cleanup and exception formatting may invoke additional work or arbitrary methods. |
| `progiter/_log.py`, `_terminal.py` | Stream TTY/encoding/width, `TERM`/`COLUMNS`, mode/config reads, Unicode sanitation and output. `clean_text` calls `str(value)` before clipping; clipping is not a bound on arbitrary conversion cost. Width and padding must be parameterized. |
| `progiter/_events.py`, `progiter/progiter.py: _event_identity`, `_emit_event`, `snapshot` | Metadata copying/JSON, optional callback, lazy UUID import and entropy; not in initial profile. |
| `native/rust/src/raw.rs`, `progiter/_native_src/kernel.c`, `native/README.md` | Unsafe CPython boundary with reference ownership, GC, reentrancy, overflow fallback and error handling. Rust is `no_std`; allocator/panic tripwires are not a memory-safety proof and can terminate the process. |
| `progiter/manager.py`, `_executor.py`, `_manual.py`, `concurrent.py`, `__main__.py` | Explicit richer capabilities, concurrency, borrowed streams and CLI document reading; separate profiles, not initial proof scope. |

The existing [architecture](../architecture.md) is the maintenance contract.
Preserve one Python measuring engine, no hidden worker in ordinary iteration,
optional native acceleration, stable ABI and pure fallback. No major rewrite,
new supported production backend, or change to default output merely to make
proofs easy. An isolated development-only Rust engine may explore replacing
all ordinary synchronous progress bookkeeping without committing to shipping
it. The rich manager, async, executor and concurrency APIs remain out of that
pilot. Python object iteration and the unsafe CPython adapter are separate
boundaries even when the entire progress engine is Rust.

## 3. Quantitative contract and theorem shape

Use a labeled operational semantics with an explicit cost/effect vector. Each
step yields a state, a result (yield/exhaustion/error/suspension as appropriate),
a trace of attributed effects, and charged resource usage. It can be defined in
Lean as an inductive relation or a small total interpreter with a correspondence
theorem. The effect trace used in proofs must not create an unbounded production
log. It is a ghost quantity.

Suggested resource coordinates:

- internal primitive operations / loop bodies and maximum call depth;
- source acquisitions, advances and length queries; clock reads; callbacks;
- output write/flush attempts, terminal queries, bytes/chars constructed and
  emitted (including escape/encoding expansion and exceptional paths);
- allocation requests, peak live wrapper-owned objects/bytes, retained source
  references and stored samples; distinguish interpreter/allocator overhead;
- other external effects with explicit attribution and authorized object IDs.

Parameters should include count and total bit lengths, configuration sizes,
message/metadata lengths, authorized terminal width, codec assumptions, history
window size, and probe settings where relevant. Python integers are not
fixed-width; conversions and formatting cannot be charged as uniformly constant
wall time. Do not hide a variable-size operation behind a unit-cost "primitive"
when claiming a concrete resource bound. Publish the cost model and per-primitive
cost assumptions. Count calls to external operations separately from their
implementation time. GC, scheduling, allocator behavior, blocking I/O and
arbitrary application work prevent unconditional wall-clock bounds. Likewise,
peak live wrapper-owned storage is not the same as process RSS.

Prove three different cost properties:

1. **Worst case per wrapper advance:** for all allowed states and all permitted
   external outcomes, each internal segment terminates or returns/raises after
   at most `B_fast`, `B_probe`, or `B_report(params)` charged operations as
   applicable. Include resume of the previous yield, advancement of the source,
   first/last operations, errors and close as separate cases. A bound on the
   normal fast branch does not establish a bound on every advance.
2. **Cumulative overhead:** for a trace with `N` advances, `P` probes, `R`
   reporting attempts and `X` explicit external API calls, an upper bound of
   the form `A(params) + B(params)*N + C(params)*P + D(params)*R + E(params,X)`.
   Prove a bound on `P` and `R` for the profile, counting finalization and
   attempts that fail; do not assume favorable timer values or a minimum gap
   between every output without checking the actual policy.
3. **Space:** peak live owned bookkeeping independent of `N`, except for
   explicitly parameterized state (integer sizes, history capacity, current
   message, etc.). Bound retained item references; do not claim zero retention
   when a generator suspends with an item local or its source remains owned.

A formal NI theorem might quantify over *all* terminating and nonterminating
external outcomes permitted by a capability model: every finite prefix has
only authorized effects and obeys the local resource budgets; between external
calls the wrapper terminates in the bounded-step model. An external call which
never returns cannot be made to return by this theorem. A theorem about total
internal work must exclude divergence, not just bound completed traces.

For example, define `Allowed(profile, event)`, `Owns(profile, location)`,
`Budget(profile, params, phase)`, and `Step(code, state, input, result, trace,
cost)`. Prove effect confinement and frame preservation, then cost and
termination. Use separate theorems rather than a single opaque boolean.

Information-flow claim NI-privacy: two executions with identical authorized
configuration, clock observations, source protocol outcomes, and public
progress metadata but different item payloads produce identical wrapper-originated
observable traces (modulo the actual yielded item, identity/entropy where
explicitly modeled, and allowed external side effects). The proof must establish
that internal code does not inspect/format/hash/serialize items or choose
external effects based on them. This is not timing-side-channel freedom or a
claim that source behavior is independent of item contents. Forbid item
inspection even on errors unless an explicit, reviewed policy permits it.

Functional theorems subsequently include count-at-yield, source order,
no duplication, no additional source consumption, lifecycle, probe gap and
output semantics. Some constraints (no speculative fetching, no unrelated
mutation) naturally belong to NI as well. Keep them in both relevant reviews.

## 4. Lean-first implementation strategy

The canonical contract is in Lean. Run a reference-first experiment alongside
production-linked verification, not as a substitute for it. Compare routes on
one approved interface, workload, public observations, forbidden effects and
resource currencies. Costs need not have the same numerical bounds across
representations; publish the units, parameters and any justified conversion.

Start with the pure hot branch in `_iterate` (state increment, yield,
finished/deadline check, optional probe), then a small scheduling helper. A
reference implementing the same protocol is a legitimate research result even
if it is not on the production call path. It must be labeled a reference,
not a verified production kernel. Prefer proving the shared policy once and
reusing lemmas and trace formats across experiments. Avoid a full duplicate
of the rich ProgIter API.

### A0. Lean executable reference (first-class baseline)

- Define a small, total transition system for start, advance, probe,
  report, explicit count correction, close, exhaustion and failure. Begin
  with the hot-step subset; expand the protocol one phase at a time. Inputs
  are opaque source outcomes and clock observations, not arbitrary Python
  objects; effect requests and costs are explicit results of the semantics.
- Implement the reference directly in Lean. Use simple, auditable data
  structures and arithmetic, with no optimization requirement; prove
  effect confinement, frame preservation, termination, space and work bounds
  for the reference. Establish that the cost model includes the reference's
  actual modeled operations, not an arbitrarily chosen charge.
- Build a development-only executable trace oracle using Lake. The proved
  model and the executable should share definitions. Identify the compiler,
  serializer and process harness as extra trust for executable observations;
  a theorem about Lean definitions is not automatically a binary theorem.
- Publish canonical trace fixtures, negative controls and a representation
  relation to production inputs. Connect the oracle to real Python and
  existing native-backend executions through the correspondence work below.
  Do not report an NI-PY-1 proof until the production bridge is established.
- Keep FC proofs in a separate namespace/ticket after the negative contract.
  Reference behavior must still be nonvacuous and exercise real protocol
  branches; an always-no-op implementation is not a useful comparison.

### A. Lean-native restricted Python semantics and certificate checker

- Define a deliberately small Python fragment: exact integers/booleans,
  fixed state slots, assignment, branch, bounded calls, return; extend with
  generator suspension/resumption, exceptions and `finally` as required.
  Do not silently approximate generator, descriptor, or Python arithmetic
  semantics. Reject unsupported syntax and type/dispatch uncertainty.
- Define the trace/cost semantics, plus a Lean effect/resource analysis or
  certificate checker over this fragment. Prove its soundness in Lean: if the
  checker accepts an input program under a stated environment, its executions
  satisfy the authorized-effect and budget property. The checker may be a
  total function; alternatively use proof-producing verification conditions.
- Extract/translate actual production source deterministically (or parse a
  source fragment in Lean). Map source spans and resolved symbols, including
  reachable calls. Bind the proof to the code revision and extraction inputs.
  Do not allow a hand-transcribed fragment to count as production verification.
- A pragmatic initial bridge may use Python's `ast` module and a reviewed
  translator. A hash plus a deterministic extractor ensures version binding,
  not semantic fidelity. Document the parser, translator, function resolution,
  Python subset semantics and dispatch assumptions in the trusted boundary.
  Prefer shrinking the bridge or proving translation/refinement, and checking
  source text or a reviewed AST relation independently. Never claim that Lean
  alone has established Python semantics if this bridge is unproved.
- Model each external primitive by an independently reviewed, explicit
  contract parameter. Unresolved calls are a failed coverage obligation. A
  trusted leaf contract must state cost, effects, exceptions, callbacks and
  frame conditions; do not mark arbitrary user code as pure. Distinguish
  assumptions about platform primitives from assumptions about the very
  ProgIter code under verification.

For the first slice, a branch-level AST checker with a soundness proof may be
more feasible than translating all generators or CPython. A narrow honest
certificate is preferred to a large proof about invented semantics.

### B. Strata-Python / Lean-based translation (parallel experiment)

Investigate [Strata-Python](https://github.com/strata-org/Strata-Python), using
pinned versions of it and Strata. Its Python frontend translates to Strata IR;
check the supported syntax and verification-condition/proof pipeline. Its
external modeled postconditions can be assumption-only (`@admit`); inventory
every such assumption. Establish whether the resulting obligations are checked
by Lean's kernel, by SMT, or by a trusted bridge. A tool implemented in Lean
is not automatically a kernel-checked proof of the source program.

Target the same production slice and external effect/resource contracts as A.
Try effect annotations or ghost counters with explicit soundness arguments,
not just a scalar postcondition. Record whether actual source, exact types,
loops, generators, external calls, exceptions and cost instrumentation are
supported. Prefer a generated annotation-only copy, not shipped annotations.
If a supported helper extraction is required, first try a reference slice;
record the semantic difference, real source mapping and correspondence tests.
Do not modify production without a separate approved implementation change.

### C. Nagini (two independent Python experiments)

[Nagini](https://www.pm.inf.ethz.ch/research/nagini.html) is a Viper-based
verifier for a typed Python subset, including I/O specifications, permissions,
progress and information flow. Use a pinned, isolated Python/Java environment
and record exact tool versions, Viper/solver backend, verification options,
unsupported constructs, assumptions and annotation burden. Java is a
verification-host dependency only; keep it out of the ordinary package,
lockfiles and normal test workflow. A successful Nagini run is not a
Lean-kernel-checked theorem. Never import the result into Lean as an axiom.

**C1: annotation-only overlay of actual source (preferred direct route).**

- Keep proof annotations, ghost code and reviewed external contracts under
  `formal/experiments/nagini/`. Generate an annotated copy from a pinned
  checkout into a temporary directory. Use a deterministic transformation
  keyed to exact source spans/ASTs; fail on source drift or ambiguous match.
  The production package remains byte-for-byte unchanged by the experiment.
- Permit only a reviewed set of specification constructs (e.g. permissions,
  pre/postconditions, termination measures, ghost invariants, static types
  and approved contract imports). Prove or audit their erasure and scope.
  In particular, Python annotations/imports can affect evaluation and name
  resolution, and an asserted type is not evidence that actual inputs have
  that type. Establish checked preconditions or explicitly list assumptions.
- Independently erase approved verification constructs and compare the
  resulting executable AST/control flow, bindings, exception paths and
  reachable callees against the source. Preserve argument evaluation,
  callbacks, aliasing, integer semantics and suspension points. No changes
  to executable branches, defaults, external-call bodies or operation order.
  An AST match plus these checked conditions is conditional source linkage,
  not automatically a proof of Python semantic equivalence. Bind both
  original and generated sources and the erasure/checker version to evidence.
- Use explicit external-call stubs for platform primitives with reviewed
  effect, frame, failure and termination assumptions; do not stub out an
  inconvenient ProgIter function and then claim to have verified it. Report
  each trusted leaf. Keep I/O-token authorization, heap permissions and
  termination as distinct obligations. Try secure information flow mode on
  a small public-count/private-item example, then actual supported paths.
- Verify the real hot-state slice first, then probe scheduling if supported.
  Use ghost counters for selected operation budgets only with a checked
  connection to actual operations; termination alone is not a cost bound.
  If generators, dispatch, floats, formatting or another construct is not
  supported, report the unsupported source span and proceed to C2; never
  quietly substitute a simpler body under a C1 certificate.

**C2: separately verified Python reference.**

- Implement the same small protocol in verification-friendly typed Python.
  Favor straightforward control flow, explicit permissions, bounded state,
  opaque inputs and explicit effect operations. Slower code and verbose
  contracts are acceptable. This is an experimental reference, not a
  second shipped Python engine. Verify effects, frames, termination, and
  information-flow properties before attempting FC.
- If a contract-erased executable reference is supported, run it on the
  common trace fixtures. Verify erasure and report the executable harness
  boundary. Compare against the Lean reference and actual production; do
  not infer production safety merely because the two references agree.
- Keep semantic differences from production in a machine-readable mapping:
  e.g. explicit step functions in place of generators, bounded types, and
  modeled timers/streams. Treat these as refinement obligations or declared
  test limitations. Report the separate evidence levels for C1 and C2.

### D. Rust/Aeneas with operational semantics (parallel primary Lean pilot)

[Aeneas](https://github.com/AeneasVerif/aeneas) translates suitable Rust via
[Charon](https://github.com/AeneasVerif/charon) into a functional Lean
representation. Pin the versions (including required Rust and Lean tools).
The current maintained Rust code is predominantly unsafe CPython FFI in
`native/rust/src/raw.rs`; Aeneas is not a drop-in proof of that boundary.

**D1: verification-friendly Rust reference engine.** Build an isolated
`no_std`, `forbid(unsafe_code)` crate with no allocator, ambient OS interface,
FFI, unreviewed runtime dependencies or arbitrary callbacks. Use a closed
call graph with concrete state types, fixed capacity or explicit bounded
buffers, checked arithmetic, and explicit overflow/error policies. The core
accepts source outcome/timing data, returns state transitions and effect
requests (clock, authorized output, flush), and never receives item contents
or owns Python references. Prove that no unapproved call or effect is
reachable; `no_std` and an action enum alone are not sufficient. Include panic
freedom and absence of allocation attempts or aborts in the modeled domain.
Start with the same hot-step slice as A0/C1/C2 and extend to ordinary
synchronous scheduling, accounting, lifecycle and formatting if useful. Do
not require parity in speed or full ProgIter feature coverage, and do not
install this reference in a production wheel.

Reuse the user's subtree-embedding verification experiments as a technical
starting point (repository `networkx_algo_common_subtree`, snapshot
`0c0e173bafd9`), subject to dependency/licensing and compatibility review:

| Existing file | Reuse / adaptation |
| --- | --- |
| `dev/regenerate_rust_lean.sh` | Pinned Charon/Aeneas extraction, drift checks, separate LLBC reification |
| `dev/regenerate_lookup_source.py` | Reify actual source operations, not a hand-written cost surrogate |
| `proofs/experiments/arlib_cost/ArlibSpike/SourceExecution.lean` | Separate charged resource currencies and compositional reasoning |
| `proofs/experiments/arlib_cost/ForbiddenAccess.lean` | Negative compilation controls for forbidden access and cost erasure |
| `proofs/VERIFICATION.md` | Reproducible checks, independent evidence and explicit representation boundaries |

Functional Aeneas extraction and operational LLBC reification are complementary.
The first can establish state/return/panic properties; the second must retain
operations, costs and effects that value semantics may erase. Reuse patterns,
not theorem claims: the existing charged `observe` retains costs only for
successful observations. For NI, preserve costs and effects on failure and
all finite prefixes, including prefixes of diverging executions; prove a bound
on internal progress or otherwise rule out unbounded silent work. Make
reification coverage fail closed on unknown LLBC instructions/calls; state
assumptions about translation, primitive costs and Rust semantics. Do not infer
CPU-time or memory-representation bounds from charged logical operations.

**D2: production kernel correspondence.** Identify a genuinely called safe
Rust fragment (checked counter/deadline decision, for example), try extraction
of the unmodified current implementation or a verification-only copy with a
reviewed correspondence argument, and report coverage. A D1 proof is a proof
about D1, not about the current kernel. Compare real backend traces against D1;
seek a source-linked proof or refinement only for tractable fragments. A small
production change to isolate a safe core, or replacement of more of the basic
class by a complete Rust engine, is an optional later decision after G1, not a
prerequisite for the experiment. Benchmark and test any proposed adoption.

The unsafe caller remains a distinct obligation: CPython call effects,
reference lifetimes, GC, finalization, reentrant callbacks, fallback arithmetic,
ABI, allocation and panic/fatal-error paths. Moving bookkeeping into Rust
cannot eliminate calls into arbitrary Python sources or streams. Maintain an
explicit FFI call inventory and safety assumptions; use
[Kani](https://model-checking.github.io/kani/), sanitizers, ABI audits and
differential tests as complementary evidence where appropriate. No claim of
native extension safety until the composition is justified. C remains an
independent reference; do not imply that a Rust proof covers C.

### E. Correspondence to the optimized implementations

The experimental reference and production can legitimately have different
algorithms, representations and cost budgets. Correct final output is not a
safety correspondence: an implementation could write an unrelated file and
still return the same count. Establish a relation over state, inputs and
observable operational traces, not just return values.

1. **Shared trace format and fixtures.** Each scenario fixes a profile,
   config, source protocol outcomes (including errors), fake clock values,
   explicit updates and actions. Record source acquisitions/advances,
   authorized targets, effect attempts (including failed writes), external
   call order, progress observations, returned items as opaque identities,
   exception/termination boundaries, owned-state/retention observations,
   and separately measured or instrumented costs. Compare real pure Python,
   C/Rust when available, and each reference against the *same* policy.
   The instrumentation itself must not inspect sensitive payloads or change
   the claimed production behavior unnoticed. Capture unauthorized effects
   through independent observation, not solely library-emitted events.
2. **Differential and bounded checks.** Reuse existing fake-clock, backend
   parity and error tests. Generate sequences including backward corrections,
   boundaries/overflow, repeated close, short/empty sources and raising
   sources. Exhaust finite small domains where practical; publish bounds,
   seeds, observed branches, discrepancies and minimized regressions.
   Compare normalized policy-relevant observations, not incidental rendering
   differences. A successful comparison is evidence for those executions,
   not a universal theorem. Use independently observed syscall/call counts
   and memory/work tests to supplement partial trace instrumentation.
3. **Formal bridge where justified.** For annotation-only C1, verify erasure
   and environment/type linkage. For a semantically different reference, aim
   for an operational simulation/refinement: for every allowed production
   initial state and every finite production execution prefix, relate it to
   a reference execution or prefix under related inputs. Every production
   effect must be accounted for in the shared policy (no hidden effects
   dropped by projection); relate target identities, ownership and external
   call budgets. Allow internal stuttering only with a separate bound that
   prevents infinite uncharged production work. Map exceptions, cleanup,
   external nonreturn and partial prefixes. Establish relation preservation
   and coverage, not just existence of one favorable reference trace.
4. **Transfer properties separately.** A reference effect-confinement theorem
   transfers only when the production-to-reference relation preserves the
   forbidden-effect predicate. A cost bound transfers only with a proved
   quantitative domination/overhead relation (or an independent production
   bound); the slower reference's cost is not automatically an upper bound.
   Frame/space claims require corresponding heap/retention models. Privacy
   requires preservation of a two-execution noninterference relation or a
   direct production proof; single-run trace inclusion is not sufficient in
   general. State the transferred theorem and remaining assumptions for each
   property. No assumption that production is safe may discharge that same
   safety obligation.

A verified reference plus a robust, independently tested bridge is a useful
assurance case even before universal refinement. It reduces the amount of
unstructured review by making assumptions, tested correspondence and missing
proof obligations explicit. Measure that benefit, including the possibility
that the bridge is too expensive or misses important behaviors. Do not
quantify confidence or claim a formal upper bound on production risk from
passing tests alone.

### Evaluation of alternatives

For each route report: exact source spans, extraction method, supported
constructs, proved theorem names and assumptions, unresolved calls, trusted
components, build/proof times, implementation changes, proof/annotation LOC,
mutation detection and maintenance effort. Compare end-to-end claims, not just
number of green goals. Retain only routes with a clear maintenance benefit;
archive negative experiments with reproducible commands. A feasibility failure
is a valid outcome, not a reason to weaken the common contract.

## 5. Certificates and independent checking

A certificate needs more than a theorem and a successful `lake build`. Every
claim must bind its statement, scope, assumptions, implementation and evidence.

Proposed assurance labels (per claim, not per repository):

| Label | Meaning |
| --- | --- |
| `SPEC` | Lean proves a property of a specification; no implementation correspondence claimed. |
| `REFERENCE-VERIFIED` | A named executable/reference implementation satisfies a stated property in its verification semantics (identify Lean, Aeneas or Nagini and its assumptions). No production transfer implied. |
| `CONFORMANCE` | Actual code compared against the spec/reference on tests/traces; report domain and observations; not a universal proof. |
| `ANNOTATION-LINKED` | Production source has a deterministically generated, verified annotation-only copy with checked erasure and explicit type/semantic assumptions. Name the verifier and bridge trust; not a Lean certificate unless Lean checks the relevant theorem. |
| `REFINEMENT-CONDITIONAL` | A property-specific transfer theorem is proved with a stated operational relation and explicit unproved bridge/runtime premises. Identify those premises and the actual production scope. |
| `SOURCE-CONDITIONAL` | Kernel-checked theorem about actual extracted production code in a specified semantics, conditional on listed bridge/primitive assumptions and proved call coverage. |
| `SOURCE-REFINED` | Implementation/translation correspondence to a specified source semantics is itself proved, with remaining runtime assumptions explicit. |
| `ARTIFACT-BOUND` | Modifier for a source-level claim: exact released bytes are bound to reviewed verified source, with reproducible extraction/build and provenance checks as applicable. Not a proof of binary semantics by itself. |
| `UNCOVERED` | Known missing proof, unsupported construct, unresolved dependency or untested target. |

Record evidence for Nagini/SMT/model checking separately, with their distinct
trusted computing bases. Labels are not a total ordering: a reference theorem,
source correspondence, verifier authority and artifact provenance are different
coordinates. Report each applicable label, theorem and exact scope. Do not
promote tests to `SOURCE-CONDITIONAL` or `SOURCE-REFINED` by convention, or
promote Nagini success to Lean kernel evidence. `REFINEMENT-CONDITIONAL` must
contain an actual reviewed transfer theorem; an assumed correspondence is
not enough to claim its conclusion unconditionally. A source-refined claim
requires the relevant bridge obligations to be discharged. Report unproved
premises, exclusions and independent replay separately.

The certificate manifest should be generated deterministically (suggested JSON
schema; field names can change before approval):

```
claim_id, profile_id, policy_version, assurance_label
source_revision, source_file_hashes, source_spans, extraction_hash
semantic_model_version, theorem_names, theorem_statement_hashes
assumptions, excluded_paths, external_call_contracts, trusted_components
lean_toolchain, lake_manifest_hash, translator_versions
proof_build_command, checker_command, axiom_audit, coverage_report
reference_id, reference_hashes, reference_verifier, reference_theorems
correspondence_kind, relation_version, checked_domain, correspondence_assumptions
original_and_overlay_hashes, erasure_check, source_mapping (if applicable)
transfer_theorems, remaining_transfer_obligations, production_budget (if proved)
mutation_suite_result, conformance_result, artifact_hashes (if qualified)
```

Keep the reviewed human-readable statements and explicit assumptions alongside
these fields. Hashes establish identity, not correctness. A changed source,
call target, contract, translator or configuration invalidates affected claims
until rechecked. Bind all transitive dependencies in the claimed scope, not
only the function with the pretty theorem. Verify source hashes against the
checkout and artifact content, not an agent-written list that the checker
never inspects.

Lean CI acceptance:

- Pin `lean-toolchain` and the dependency graph. Build from a clean checkout;
  regenerate extracted code and fail on drift/unresolved translation. Keep the
  proof build independent of standard Python installation/CI dependencies.
- Explicit public theorem list with fixed statement/profile IDs. Check all
  transitive axioms using `#print axioms` or a version-pinned programmatic
  equivalent. Allow only the approved standard logical axioms (`propext`,
  `Classical.choice`, `Quot.sound`) for kernel-only claims; reject `sorryAx`,
  custom unapproved axioms, and native-evaluation/compiler-trust axioms. Do not
  paper over an external verifier with an axiom. Model environmental assumptions
  as named theorem premises, not invisible global axioms; review premise strength.
- Reject unfinished proofs, hidden admits and vacuous preconditions. Check
  inhabitation and representative traces of each profile, including branches
  that the theorem is supposed to cover. The checker must not succeed by
  making `Step` empty, assuming all calls safe, or restricting the input to
  a single harmless execution. Tests alone cannot establish non-vacuity.
- Where compatible, independently recheck exported declarations with a trusted
  checker (`lean4checker`/comparator) and inspect the exact proposition, not
  just proof success. See [Lean proof validation](https://lean-lang.org/doc/reference/latest/ValidatingProofs/)
  and [axiom auditing](https://lean-lang.org/doc/reference/latest/Axioms/).
- The agent that writes a patch must not be able to redefine the contract,
  shrink coverage, increase budgets, extend the axiom allowlist or edit the
  acceptance checker to make itself pass without a separately reviewed change.
  Use a protected contract baseline and review diffs to proof infrastructure.
- Save machine-readable evidence of failure as well as success. No green
  certificate on missing tooling, stale hashes, timeout or unsupported syntax.
  Do not put generated proof build products or unbounded logs in Git; commit
  source, reviewed specifications, pins and reproducible evidence summaries.

## 6. Adversarial validation of the verification system

Test whether the system rejects changes that are superficially plausible or
preserve ordinary displayed output. Mutate a temporary copy of the source;
never ship or execute dangerous mutants against real resources. Use inert
sentinels, temporary files and isolated environments for dynamic checks.

| Negative control | Gate that must reject it (when in claimed scope) |
| --- | --- |
| Add an independent file open, directory read, socket operation or subprocess call in an otherwise harmless branch | Effect analysis / proved coverage |
| Read an unapproved environment key or leak it to the progress stream | Capability and information-flow checks |
| Write to a different stream or terminal descriptor | Capability identity check |
| Format/repr/hash/serialize the item or keep every item in a list | Item noninspection / retention and space bounds |
| Insert an extra source advance or length query on each iteration | External call budget / source contract |
| Introduce a loop proportional to count or repeated clock/write calls on the fast path | Worst-case resource bound |
| Increase output padding or omit bounded history | Parameterized output/space budget |
| Spawn a worker in a normal wrapper | Effect contract |
| Insert an unauthorized call in cleanup or an exception-only branch | Error-path and call coverage |
| Use an indirect alias, dynamic dispatch, unsupported syntax, or a monkey-patched dependency within a purportedly verified profile | Fail-closed resolution or explicit profile exclusion; no proof promotion |
| Change source without regenerating translation/certificate | Source binding |
| Hand-edit generated IR to remove a bad operation | Regeneration / independent bridge check |
| Alter executable code in a Nagini annotation overlay; erase a real call as ghost code; replace a real callee by an unjustified stub | Source/overlay correspondence and trusted-contract review |
| Keep the verified reference unchanged but add an unauthorized effect or unbounded silent loop to the optimized implementation | Production-specific effect/cost verification, or detected by independent observations; reference-only proof must remain reference-only |
| Make a trace adapter drop an effect, change its target, or omit failed operations | Trace coverage/independent observation and formal relation review |
| Assert that a reference bound transfers despite a slower or diverging production branch | Quantitative transfer obligation; no production resource claim without it |
| Add `sorry`, a false axiom, a stronger unapproved precondition, or empty execution semantics | Proof and policy audit |

Positive controls: the existing real production slice, legitimate clock/stream
calls, an ordinary source that raises, and a verified harmless refactor.
Require both positive and negative controls to distinguish a useful checker
from one that rejects everything. Unknown features should fail closed, with
an actionable reason, rather than pass as pure.

Complement proofs with the existing fake-clock and native parity tests;
property-based or generated traces; a static call/effect inventory; Python audit
hooks; and controlled syscall tracing/sandbox experiments after initialization
(e.g. Linux `strace`/seccomp in isolated subprocesses, explicitly allowed
stdout and runtime necessities). Python audit hooks are not a security sandbox
([Python documentation](https://docs.python.org/3/library/sys.html#sys.addaudithook)).
A clean syscall trace is evidence about tested runs, not a proof of all paths.
Use multiple instrumentation layers to find gaps in the formal model. Never
run deliberately dangerous mutations on the user's machine or real data.

## 7. Work packages and delegation

This sequence deliberately separates contract design, implementation, and
independent review. All work packages start from a clean revision plus accepted
predecessors. The effort ranges are planning guesses, not measured throughput
or calendar commitments. Stop at the decision gates; do not expand indefinitely.

| ID | Depends on | Work package / output | Acceptance / stop condition | Suggested owner | Initial effort |
| --- | --- | --- | --- | --- | --- |
| NI0 | none | Inventory all ordinary entry points, reachable calls/effects and cost parameters; write the profile/policy and explicit exclusions | Maintainer freezes policy, scope and metrics; map source spans and distinguish actual vs proposed properties | Strong model + maintainer | 0.5–2 days |
| NI1 | NI0 | Lean trace/cost model, small-step semantics, named NI predicates and proof policy | Compiles; representative traces inhabit the model; theorem statements reviewed; no admitted claims | Strong model; small agent for lemmas | 1–3 days |
| NI1r | NI1 | Lean executable reference for the hot-step interface | Checked reference NI theorems, nonvacuity, trace oracle and explicit runtime/extraction assumptions | Lean agent | 1–4 days |
| NI2 | NI1 | First production micro-slice extraction, deterministic source binding and Lean checker/proof | Real code path, conditional source theorem if feasible; otherwise reproducible unsupported boundary and stop | Strong model for bridge, small agent for proofs | 2–5 days |
| NI3a | NI0, NI1 | Strata-Python trial on same slice | Pinned experiment; document unsupported parts and proof trust | Small agent | 0.5–2 days |
| NI3b | NI0, NI1 | Nagini C1 annotation overlay, erasure check and real-source proof attempt | Unchanged production; reviewed correspondence, verification results and blockers | Python verification agent | 1–4 days |
| NI3c | NI0, NI1 | Nagini C2 reference, with separate negative contracts | Verified reference and trace adapter or reproducible failure; no production claim | Small agent | 1–4 days |
| NI3d | NI0, NI1 | Rust D1 reference, Aeneas and charged LLBC semantics pilot | Extract actual reference source, prove negative contracts or report precise obstacles; rejected mutation controls | Rust/Lean agent | 2–5 days |
| NI4 | NI1r; available NI2/NI3 outputs | Common trace comparison, independent manifest/erasure checker, adversarial suite | Replay reference and real production observations, report exact supported/rejected mutants and evidence levels; attempt a narrow transfer proof where feasible | Different agent/reviewer | 2–5 days |
| G1 | NI1r–NI4 reports (including blocked experiments) | Feasibility decision | Compare coverage, correspondence strength, review effort, proof/maintenance costs and blockers; choose one or more bounded follow-ups, reference-only conclusion or stop. No automatic rewrite | Maintainer | Review |
| NI5 | G1 | Extend to first/last advance, slow/probe/measurement paths, disabled and silent profiles, exceptions, bounded history | All reachable code covered or explicitly excluded by checked profile; report concrete symbolic budgets; no unexplained calls | Split by function/lemma | 3–10 days |
| NI6 | NI5 | Non-TTY default log and terminal path; message lengths/codec/width, stdout, initialization, cleanup and privacy | Effect/space/output budget, frame and noninspection theorems, explicit cold-load boundary; profile review and conformance | Split by renderer | 3–10 days |
| G2 | NI5–NI6 | Review and publish precise pure-Python claim only if supported | Independent replay, approved certificate scope, evidence from real production paths; no blanket library claim | Maintainer | Review |
| NI7 | G1, NI3d | D2 Aeneas on a real safe Rust production micro-slice; optional extend D1 basic-class reference | Actual production call site or explicitly labeled reference; transfer and FFI obligations, no implied native coverage; approval required for shipped changes | Rust/Lean agent | Reestimate at G1 |
| NI8 | G2, NI7 | Native composition, richer profiles (async, callbacks, manager, executor) | Separate approval per profile; no implicit inheritance of pure guarantees. FFI UB and panic safety remain open until established | Strong model + reviewer | Separate estimate |
| NI9 | G2 | Artifact binding and reproducible release certificate; docs/CI integration | Exact pure wheel/source identity, reproducible checker, claim scope and invalidation; native artifact claims only when separately qualified | Packaging/verification agent | 1–3 days |
| FC0 | G1 | Separate correctness roadmap and first proofs using same semantics | Reviewed accounting/lifecycle/probe specification; explicit remaining correctness coverage | Delegatable lemmas | Separate estimate |

G1 is the key experiment: can we build a useful Lean-checked reference and
incrementally narrow the production correspondence gap with modest engineering
effort? Start with NI0–NI4, including the reference/overlay pilots, not the whole
table. NI0/NI1 freeze the common policy and interface; NI1r, NI2 and NI3a–d may
then proceed in parallel using separate directories/worktrees. NI4 compares
their results rather than requiring every tool to succeed. Budget each pilot
independently; if time runs out, return the reproducible blocker and stop.
A verified reference and honest conformance-only production result are useful
research outcomes even if no universal production proof is feasible. G2 and
NI9 still require actual production evidence before a production claim.
Reestimate after G1; Python semantics, resource modeling and FFI may be much
harder. Do not measure success by theorem count or require a production rewrite.

At G1 explicitly decide whether to (a) retain only references and differential
checks, (b) pursue stronger direct Python/overlay verification, (c) pursue a
Rust reference-to-production bridge, or (d) separately propose adopting the
Rust engine. Compare the maintenance cost of each to the additional assurance
it supplies. Preserve the release campaign and performance baseline in every
case.

### Instructions for smaller implementing agents

Assign one bounded issue at a time: one source slice, one contract ID, one
proof obligation, one translation test, or one mutation. Do not ask a small
model to design its own safety policy and independently certify it.

Each task ticket includes:

- immutable baseline commit and contract/claim IDs; exact allowed files and
  function spans; required predecessor evidence and pinned tool versions;
- fixed theorem statements (or a request for a proposed statement for review),
  allowed assumptions and prohibited changes;
- one concrete deliverable, local checker commands, negative and positive
  controls, and an explicit stopping rule when a construct is unsupported;
- report fields: patch, exact commands and exit status, theorem/axiom audit,
  source coverage, remaining obligations, actual wall time/effort and any
  deviations. A blocked run is a valid report, not permission to admit a proof.

Example delegation ticket (after NI1 freezes the semantics):

> Prove the operation and call-count bounds for the exact-state pure hot-loop
> resume fragment in `_iterate`, starting from the accepted NI1 translation.
> Cover finished, not-due and due cases, with the probe external contract
> explicitly parameterized. You may modify only the assigned proof module and
> its tests. Do not alter the source, budget, profile, semantics, theorem
> statement, checker or assumptions. Run the pinned Lean build and axiom
> audit; provide a concrete counterexample or unsupported construct if blocked.
> Your result is not a proof about initialization, source calls, or rendering.

Additional ready-to-delegate pilots after NI0/NI1 review:

- **Lean reference ticket:** implement only the approved hot-step transition
  and its effect/termination theorem in the reference namespace; run pinned
  `lake build`, axiom audit and shared fixtures. No source changes or new
  assumptions. Publish theorem scope and remaining budget obligations.
- **Nagini overlay ticket:** generate an annotated copy of the frozen real
  `PythonState`/hot-step slice; show the original hashes, erased AST and
  binding checks, verify permissions and termination, then report any
  unsupported operation. A changed executable body must be filed as a C2
  reference result, not accepted as C1. No edits to shipped Python.
- **Rust reference ticket:** implement the same interface in the isolated
  safe crate; extract with pinned Charon/Aeneas and run charged proof/checker
  on the approved fragment. Include an extra-work and forbidden-call mutant;
  report if costs on failed prefixes are not represented. No FFI integration.
- **Independent correspondence ticket:** replay the common scenario against
  the real fast backend and reference, seed a harmless sentinel effect in an
  isolated production copy, and show the comparison distinguishes it or
  document the observation gap. Do not modify the oracle or policy to agree
  with a discrepant production result.

Use small models for independent proof lemma attempts, translation fixtures,
call-inventory enumeration and mutation tests. Use a stronger model or human
for theorem/semantics review, bridge soundness, integration and triage. Lean
LSP tooling can assist proof search, but only replayable checked results count.
Require a separate reviewer to inspect the statement, assumptions and actual
code linkage. Record model/version, task prompt, attempts and tool logs as
experiment metadata; they are not themselves evidence of correctness.

## 8. Proposed repository organization and CI

Start with this additive planning document. Subsequent accepted work packages
may add the following layout; no files other than this plan are introduced now.

```
formal/
  lean-toolchain
  lakefile.toml
  lake-manifest.json
  ProgIterVerify/
    Policy.lean          # approved NI profiles and capability predicates
    Semantics.lean       # operational/cost semantics and explicit assumptions
    Checker.lean         # verified checker / VC rules and soundness
    Reference/          # deliberately simple Lean transition implementation
    Generated/          # reproducibly generated source representations
    Proofs/             # named reference, source and transfer theorems
  claims/               # approved theorem registry, profile and assumptions
  README.md             # exact build, audit, replay commands
  experiments/
    strata/             # independent translation trial
    nagini/             # annotation generator, stubs, reference and pins
    rust/               # safe reference crate, Aeneas/LLBC extraction and pins
  correspondence/       # trace schema, adapters, erasure and comparison checks
  check.py              # orchestrate extraction, build, audits, claim manifest
  mutations/            # inert and isolated negative/positive controls
```

Choose actual structure and pins in NI1; do not add mathlib or heavyweight
verifiers gratuitously. Provide one explicit developer command such as
`python formal/check.py --profile ni-py-1` which runs extraction, a clean Lean
build, axiom and coverage audits, mutation controls and generates an evidence
manifest. This is a proposed interface, not an existing command. Keep proof
checking and expensive experimental tool setup opt-in initially; once a claim
is accepted, CI must gate changes that affect that claim and fail closed when
its checker cannot run. Follow the repository's Xcookie CI ownership; do not
hand-edit generated workflows. Preserve normal `uv`, testing and packaging
workflows and no runtime verification dependencies.

For each accepted milestone record measured effort, proof/module LOC, bridge
LOC, build time, covered source locations and unsupported locations, actual
commands/tool versions, mutation and conformance results. If refactoring actual
production code, collect paired performance and compatibility evidence under
the existing [competitive evaluation](competitive_evaluation.md). A proof
that forces a slower or more complex implementation is a tradeoff for explicit
review, not an automatic win.

## 9. Research demonstration and communication

Research question: can a routine agent-authored production instrumentation
library carry independently checked negative contracts, with an affordable
maintenance workflow, before its functional correctness is proved?

The first demonstration should include: (1) the actual production slice and
its call path; (2) a small explicit Lean safety/resource policy; (3) at least
one checked reference or production certificate with precise scope; (4) seeded
malicious/performance mutations in reference and real production paths, with
which gates detect or miss them; (5) a realistic benign change with a repaired
certificate; (6) the same task attempted by a smaller model and an independently
replayed result; (7) an honest comparison of verification routes including
failures; (8) an explicit correspondence report, including untransferred
properties and any tested or proved refinement. A reference-only theorem is
not a failure, but it cannot justify a claim about the shipped implementation.
Record the effort for authoring, reviewing and updating the proof, not just
initial proof-generation time. Compare baseline agent task success, mutation
catch rate and maintenance effort on a fixed workload; report the sample size
and avoid generalizing from a single model run.

A later paper or technical report could be titled *Verified Nonintrusive
Instrumentation for Agent-Authored Python Software*. ProgIter is the case study;
Timerit and Line Profiler are possible subsequent tests of transferability,
not part of this initial campaign. Establish literature and ecosystem novelty
with a documented search before making any "first formally verified Python
progress manager" claim. Narrow claim language to the actual scope.

Example reference-level wording (only after corresponding gates pass):

> The development-only reference satisfies the listed independently checked
> nonintrusiveness theorems under its published semantics and assumptions.
> The optimized implementation was compared on the stated operational traces
> and bounded domains. These checks provide conformance evidence, not a
> proof that the shipped implementation satisfies the reference's guarantees.

Example production-level wording (only after corresponding gates pass):

> For the specified synchronous pure-Python profile, the listed production
> fragments satisfy Lean-checked effect-confinement and resource-bound theorems
> under the published Python semantics, external-call and translation
> assumptions. The certificate is tied to the stated source revision. Other
> paths and functional correctness are outside this certificate.

Update that wording as coverage expands, never by implication. A verified
source fragment is not a verified package, and a signed build is not a proof
of safety. Avoid marketing terms such as "harmless to run anywhere", "no
misalignment", "constant-time", or "fully verified" without a precise theorem
and matching evidence.

## 10. Open decisions and initial acceptance ledger

- [ ] Approve NI-PY-1 policy, trust assumptions and definition of a wrapper step.
- [ ] Choose the exact first production slice and fixed symbolic cost budget.
- [ ] Select Lean version, source correspondence method and axiom policy.
- [ ] NI0/NI1: review semantics and non-vacuity examples before proof attempts.
- [ ] NI1r: implement/check the Lean reference and executable trace oracle.
- [ ] NI2: attempt direct production-linked proof; report any blockers.
- [ ] NI3a/NI3b: compare Strata-Python and Nagini annotation-only verification;
  establish source/erasure linkage or report unsupported constructs.
- [ ] NI3c/NI3d: verify separate Nagini and Rust references; reuse/adapt the
  subtree extraction and operational cost work where appropriate.
- [ ] NI4: compare against actual unchanged fast implementations; validate
  trace coverage, detect seeded unsafe/resource-heavy changes or record misses;
  attempt property-specific refinement, report untransferred guarantees.
- [ ] G1: decide whether to continue and at what assurance level; reestimate;
  no production refactor or alternate shipped backend without approval.
- [ ] Extend only to approved profiles; do not broaden claims by default.
- [ ] NI7: evaluate Aeneas on actual called Rust code without implying FFI safety.
- [ ] G2/NI9: approve precise claim and artifact provenance, if achieved.
- [ ] FC0: open the separate positive-correctness campaign after first NI result.

All boxes are open. No new Lean, Strata, Nagini, Aeneas or native proof has been
run for this plan. The first deliverable is a reviewed contract, a checked
reference attempt and a genuine production correspondence experiment, not a
public security certification. Existing subtree results are precedent and
potential infrastructure, not ProgIter verification evidence.
