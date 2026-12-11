# M4: Offline discovery and API ergonomics

This tranche implements the local discovery surface in the [3.0 roadmap](progiter_3_roadmap.md).
Base: `189877a61b0b` (M3). This does not change the default output mode,
scheduler, measurement semantics, environment policy, package version, or
mandatory dependencies.

## Installed reference

```
python -m progiter --help
python -m progiter --examples
python -m progiter --version
```

`progiter/quickstart.rst` is the single authoritative compact guide. The CLI
reads it via `importlib.resources`; the Sphinx quickstart includes the same
file, and both source and binary distributions explicitly include it. The
README presents a shorter entry point with independently runnable examples.
There are no generated documentation copies to synchronize. The CLI imports
argparse only when invoked. It does not run any example or perform network
requests.

The reference explains counting at yield versus confirmed manual work,
partial consumption, exceptions, reset, disabled versus silent measurement,
backend selection, stream routing, environment precedence, and synchronous
refresh limitations. It explicitly identifies unimplemented future APIs and
compatibility no-ops. A new example is executable by the ordinary pytest suite
when added using the same RST Python code directive convention.

## Typed and inspectable API

`ProgIter[T]` retains the iterable item type; its constructor and `__iter__`
share T. The manager task classes retain that type, and the public factories
`pm.progiter`, `pm.new`, and `pm(...)` declare their existing positional
argument order and return `ManagedProgIter[T]`. Context management retains
the task type. `set_postfix` exposes `refresh` explicitly. Manager options
and less-common compatibility arguments still flow through kwargs: avoid
introducing a parallel config schema or changing alias precedence in M4.

The public factory signature is now explicit rather than variadic; custom
subclasses overriding the manager factory should accept the established
factory signature. Direct runtime behavior of the supported factory forms
is covered by tests. Manual tasks have no iterable item type to infer;
strictly typed consumers can use `ProgIter[object](total=n)` or an explicit
annotation. Full static-checker and version-matrix validation remains to be
done; `dev/devcheck/progiter_types.py` is a consumer inference fixture for
mypy (Python >= 3.11 checker, due to typing.assert_type). The library itself
continues to support Python 3.10.

## Offline LLM evaluation

`dev/benchmarks/llm_usability.py` defines version 1 of the task corpus:
six API-conformance tasks (two marked held-out for tuning) and one distinct
adoption task. Each has a prompt, a hand-written reference, and an executable
oracle. The held-out designation is for evaluation splits, not a claim that
these public fixtures are secret. The adoption task intentionally does not
require ProgIter and does not count library choice as correctness.

```
python dev/benchmarks/llm_usability.py list
python dev/benchmarks/llm_usability.py prompt manual-bytes --condition name
python dev/benchmarks/llm_usability.py prompt manual-bytes --condition guide
python dev/benchmarks/llm_usability.py check manual-bytes candidate.py
python dev/benchmarks/llm_usability.py self-test
```

Capture the exact model/version, conditions, prompt, candidate, elapsed time,
retries, token counts, and oracle result when conducting model experiments.
Compare first attempts separately from repair attempts. Track adoption choice
separately from conformance. The checker runs **trusted code** in a subprocess
with a timeout; it is not a sandbox and must not be used to execute untrusted
candidate code without an appropriate external isolation policy.

The initial baseline is the reference solutions passing 7/7 cases, not a
model evaluation or a claim of model adoption. Actual model comparisons,
additional documentation conditions (signatures and source access), competitor
adoption, log interpretation, and eventual JSONL/async/executor cases remain
open. The fixture does not invoke an LLM or require any GPU, network, or
external model infrastructure.

## Validation

On CPython 3.13.5, Linux, using the supplied xdoctest source at `2d22f2dee22e`:

- Full source tests including xdoctest: 209 passed, 7 skipped, 1 xfailed.
  The xfail is the existing fast-to-slow sampling regression. Three additional
  skips relative to M3 are the demo examples gated by DEMO_PROGRESS, which
  are now correctly parsed after repairing a malformed manager docstring.
- 14 standalone Python code blocks in the README and guide are executed by
  `tests/test_discoverability.py`; its remaining three tests cover CLI and
  type/factory introspection and factory behavior.
- Built pure Python wheel and sdist without network or build isolation;
  installed wheel in a fresh venv with no optional dependencies. All nine
  bundled guide examples passed, CLI output matched the installed resource,
  `py.typed` was present, and wheel metadata had no mandatory requirements.
- Seven hand-written usability reference solutions passed their oracles.
- No mypy/pyright executable or Sphinx installation was available; neither
  static-checker results nor a rendered documentation build are claimed.
  Full performance and platform comparisons remain for M6/M10.

## Next

M4 implementation is in place, with empirical model evaluation and static
checker validation outstanding. M5 should expose the existing snapshot
boundary and add versioned structured events, using the same authoritative
engine and updating the guide and corpus as APIs actually become available.
