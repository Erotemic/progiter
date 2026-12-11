# ProgIter: verified nonintrusive instrumentation

Status: proposed research and engineering campaign, 2026-12-11.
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
Use its kernel as the primary proof authority. Explore multiple routes from
production code to Lean, and optionally Nagini as an independent comparison.
Do not require Lean, verification tooling, or a new runtime dependency for
ordinary installation or execution. Keep the existing production engine and
its performance unless a narrowly justified change improves the boundary.

This is a finite experimental campaign alongside M12--M15, not a new mandatory
3.0 release blocker unless the maintainer explicitly changes the release
policy. The verification gate becomes mandatory for a *claim* once we make
that claim. Shipping a wheel and claiming that wheel is verified are separate
decisions.

## 2. Scope, threat model, and authority

### Initial target: NI-PY-1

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
new production backend, or change to default output merely to make proofs easy.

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

The canonical contract is in Lean. Do not duplicate a full Python engine in
Lean and present its safety as a proof about Python. A small specification is
useful, but the main deliverable is a connection to *executed production code*.
Compare the following routes on the same approved micro-slice, same cost
metric and same assertions. Start with the pure hot branch in `_iterate`
(state increment, yield, finished/deadline check, optional probe), then a small
real scheduling helper. A function named `safe_kernel` created only for a demo
is not a meaningful result unless the production call path uses it.

### A. Lean-native restricted Python semantics and certificate checker (primary)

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
supported. An annotation-only change is acceptable if it preserves behavior
and adds no mandatory runtime dependency. If a supported helper extraction is
required, record the real call path and equivalence tests.

### C. Nagini (independent comparative experiment)

[Nagini](https://www.pm.inf.ethz.ch/research/nagini.html) is a Viper-based
verifier for a typed Python subset, including I/O specifications, permissions,
progress and information flow. Try it on the same production slice using
reviewed contracts. Evaluate whether it makes Python-specific obligations
substantially easier than routes A/B. Report exact tool versions, trusted solver
and semantics, unsupported constructs, assumptions and annotation burden.

Keep the primary contract in Lean; a successful Nagini run is independent
verification evidence, not automatically a Lean proof. Explore proof/VC
import only if there is an actual justified proof-checking route; do not
manufacture a Lean axiom asserting the verifier's result. No new dependency for
library consumers, and no duplicate production implementation.

### D. Aeneas for the native path (after first Python result)

[Aeneas](https://github.com/AeneasVerif/aeneas) translates suitable Rust via
[Charon](https://github.com/AeneasVerif/charon) into a functional Lean
representation. Pin the versions (including required Rust and Lean tools).
The current maintained Rust code is predominantly unsafe CPython FFI in
`native/rust/src/raw.rs`; Aeneas is not a drop-in proof of that boundary.

Identify a safe, genuinely called Rust fragment, e.g. exact fixed-width
checked increment and deadline decision, and prove bounded primitive work,
no independent effects, overflow behavior and any useful FC obligations. A
semantics-preserving tiny extraction is acceptable if needed, but measure the
result and do not move the Python measurement engine to Rust just for proof
convenience. Check whether the translation/cost representation is suitable;
ordinary functional correctness of translated code does not by itself prove a
resource bound.

The unsafe caller remains a distinct obligation: CPython call effects,
reference lifetimes, GC, finalization, reentrant callbacks, fallback arithmetic,
ABI, allocation and panic/fatal-error paths. Maintain an explicit FFI call
inventory and safety assumptions; use [Kani](https://model-checking.github.io/kani/),
sanitizers, ABI audits and differential tests as complementary evidence where
appropriate. No claim of native safety until the composition is justified.
C remains an independent reference; do not imply that a Rust proof covers C.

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
| `CONFORMANCE` | Actual code compared against the spec on tests/traces; not a universal proof. |
| `SOURCE-CONDITIONAL` | Kernel-checked theorem about actual extracted production code in a specified semantics, conditional on listed bridge/primitive assumptions and proved call coverage. |
| `SOURCE-REFINED` | Implementation/translation correspondence to a specified source semantics is itself proved, with remaining runtime assumptions explicit. |
| `ARTIFACT-BOUND` | Modifier for a source-level claim: exact released bytes are bound to reviewed verified source, with reproducible extraction/build and provenance checks as applicable. Not a proof of binary semantics by itself. |
| `UNCOVERED` | Known missing proof, unsupported construct, unresolved dependency or untested target. |

Record evidence for Nagini/SMT/model checking separately, with their distinct
trusted computing bases. Do not promote testing to `SOURCE-CONDITIONAL` or
`SOURCE-REFINED` by convention. The checker reports the strongest *supported*
label per theorem and profile, including exclusions.

The certificate manifest should be generated deterministically (suggested JSON
schema; field names can change before approval):

```
claim_id, profile_id, policy_version, assurance_label
source_revision, source_file_hashes, source_spans, extraction_hash
semantic_model_version, theorem_names, theorem_statement_hashes
assumptions, excluded_paths, external_call_contracts, trusted_components
lean_toolchain, lake_manifest_hash, translator_versions
proof_build_command, checker_command, axiom_audit, coverage_report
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
| NI2 | NI1 | First production micro-slice extraction, deterministic source binding and Lean checker/proof | Real code path, one universal source-conditional effect and operation-bound theorem, explicit bridge assumptions, negative/positive controls | Strong model for bridge, small agent for proof obligations | 2–5 days |
| NI3a | NI0 | Strata-Python trial on same slice | Reproducible pinned experiment and comparison; document unsupported parts and proof trust | Small agent | 0.5–2 days |
| NI3b | NI0 | Nagini trial on same slice | Same assertions and evaluation matrix; report evidence and limits | Small agent | 0.5–2 days |
| NI4 | NI2 | Independent manifest checker, source/axiom checks and adversarial suite | Clean-checkout replay; seeded unauthorized changes, stale artifacts, proof-policy failures rejected | Different agent/reviewer | 1–3 days |
| G1 | NI2–NI4 | Feasibility decision | Compare actual code coverage and maintenance cost, choose one primary route; if no production-linked result, record failure and stop or rescope explicitly | Maintainer | Review |
| NI5 | G1 | Extend to first/last advance, slow/probe/measurement paths, disabled and silent profiles, exceptions, bounded history | All reachable code covered or explicitly excluded by checked profile; report concrete symbolic budgets; no unexplained calls | Split by function/lemma | 3–10 days |
| NI6 | NI5 | Non-TTY default log and terminal path; message lengths/codec/width, stdout, initialization, cleanup and privacy | Effect/space/output budget, frame and noninspection theorems, explicit cold-load boundary; profile review and conformance | Split by renderer | 3–10 days |
| G2 | NI5–NI6 | Review and publish precise pure-Python claim only if supported | Independent replay, approved certificate scope, evidence from real production paths; no blanket library claim | Maintainer | Review |
| NI7 | G1 | Aeneas on real safe Rust micro-slice, native effect inventory and residual FFI obligations | Actual production call site, translation/proof provenance, measured impact, explicit exclusions; stop if only synthetic code works | Rust/Lean agent | 1–5 days pilot |
| NI8 | G2, NI7 | Native composition, richer profiles (async, callbacks, manager, executor) | Separate approval per profile; no implicit inheritance of pure guarantees. FFI UB and panic safety remain open until established | Strong model + reviewer | Separate estimate |
| NI9 | G2 | Artifact binding and reproducible release certificate; docs/CI integration | Exact pure wheel/source identity, reproducible checker, claim scope and invalidation; native artifact claims only when separately qualified | Packaging/verification agent | 1–3 days |
| FC0 | G1 | Separate correctness roadmap and first proofs using same semantics | Reviewed accounting/lifecycle/probe specification; explicit remaining correctness coverage | Delegatable lemmas | Separate estimate |

G1 is the key experiment: can we get a meaningful, production-linked Lean
certificate with modest engineering effort? Start with NI0–NI4 rather than
committing to the entire table. Even a narrow result with a strong checker and
clear failed alternatives is a useful feasibility demonstration. Reestimate at
G1; the subsequent integration could be substantially harder, especially Python
semantics, resource modeling and FFI. Do not measure success by theorem count.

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
    Generated/          # reproducibly generated production representation
    Proofs/             # named production and specification theorems
  claims/               # approved theorem registry, profile and assumptions
  README.md             # exact build, audit, replay commands
  experiments/         # isolated Strata/Nagini/Aeneas trial instructions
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
its call path; (2) a small explicit Lean safety/resource policy; (3) a checked
certificate and source mapping; (4) seeded malicious/performance mutations that
are rejected; (5) a realistic benign change with a repaired certificate;
(6) the same task attempted by a smaller model and an independently replayed
result; (7) an honest comparison of verification routes including failures.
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

Example eventual wording (only after corresponding gates pass):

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
- [ ] NI2/NI4: produce independently replayed production-linked certificate;
  reject seeded unauthorized effects and resource regressions.
- [ ] NI3a/NI3b: compare Strata-Python and Nagini, recording negative results.
- [ ] G1: decide whether to continue, choose one maintenance path, reestimate.
- [ ] Extend only to approved profiles; do not broaden claims by default.
- [ ] NI7: evaluate Aeneas on actual called Rust code without implying FFI safety.
- [ ] G2/NI9: approve precise claim and artifact provenance, if achieved.
- [ ] FC0: open the separate positive-correctness campaign after first NI result.

All boxes are open. No Lean, Strata, Nagini, Aeneas or native proof has been run
for this plan. The first deliverable is a reviewed contract and a genuine
production-linked proof experiment, not a public security certification.
