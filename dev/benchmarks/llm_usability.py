"""Versioned, offline coding-agent tasks and deterministic executable oracles.

This is an evaluation *fixture*, not a model client or security sandbox.
Run only trusted candidate code in an appropriately isolated environment.
The candidate is executed in a subprocess with a timeout; this does not
restrict its filesystem, network, or subprocess access.

Examples:
    python dev/benchmarks/llm_usability.py list
    python dev/benchmarks/llm_usability.py prompt manual-bytes --condition guide
    python dev/benchmarks/llm_usability.py check manual-bytes candidate.py
    python dev/benchmarks/llm_usability.py self-test
"""
from __future__ import annotations

import argparse
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass


CORPUS_VERSION = 4
ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Case:
    prompt: str
    reference: str
    oracle: str
    split: str = 'development'
    category: str = 'conformance'


CASES = {
    'wrap-loop': Case(
        prompt="Implement squares(items, stream) using ProgIter with mode='log'. Return a list of squared inputs, including for one-shot iterables. Send progress only to stream, and label the task Squares.",
        reference='''
            from progiter import ProgIter
            def squares(items, stream):
                return [i * i for i in ProgIter(items, desc='Squares', mode='log', stream=stream)]
        ''',
        oracle='''
            from io import StringIO
            for values in ([1, -2, 3], [], [4]):
                out = StringIO()
                assert squares(iter(values), out) == [x*x for x in values]
                text = out.getvalue()
                assert 'Squares: started' in text and 'Squares: completed' in text
                assert '\\r' not in text
        '''),
    'manual-bytes': Case(
        prompt="Implement download(chunks, write, total, stream) using ProgIter manual progress in log mode. Call write(chunk) before reporting its byte length. Do not swallow exceptions. Return the ProgIter after success; on failure its log must report failed and count only successful writes. Label it Download.",
        reference='''
            from progiter import ProgIter
            def download(chunks, write, total, stream):
                with ProgIter(total=total, desc='Download', mode='log', stream=stream) as prog:
                    for chunk in chunks:
                        write(chunk)
                        prog.update(len(chunk))
                return prog
        ''',
        oracle='''
            from io import StringIO
            out = StringIO()
            written = []
            task = download([b'a', b'bc'], written.append, 3, out)
            assert written == [b'a', b'bc']
            assert task.n == 3 and task.status == 'completed'
            out = StringIO()
            error = ValueError('write failed')
            def write(chunk):
                if chunk == b'bc':
                    raise error
            try:
                download([b'a', b'bc'], write, 3, out)
            except ValueError as exc:
                assert exc is error
            else:
                raise AssertionError('exception suppressed')
            assert 'Download: failed, 1/3' in out.getvalue()
        '''),
    'unknown-total': Case(
        prompt="Implement receive(source, stream) using ProgIter in log mode. source is a generator with no length hint. Consume it exactly once without materializing it before progress starts. Return (items, task), where task is the finalized ProgIter. Use description Receive.",
        reference='''
            from progiter import ProgIter
            def receive(source, stream):
                task = ProgIter(source, desc='Receive', mode='log', stream=stream)
                return list(task), task
        ''',
        oracle='''
            from io import StringIO
            out = StringIO()
            def source():
                assert 'Receive: started' in out.getvalue()
                yield 'first'
                yield 'second'
            items, task = receive(source(), out)
            assert items == ['first', 'second']
            assert task.total is None and task.n == 2 and task.status == 'completed'
            assert 'Receive: completed, count=2' in out.getvalue()
        '''),
    'early-exit': Case(
        prompt="Implement find_first(items, predicate, stream) using ProgIter in log mode. Return (first matching item or None, task). Stop as soon as an item matches. The returned task must be finalized deterministically even when the source iterator is retained. Do not claim completion if you exited early.",
        reference='''
            from progiter import ProgIter
            def find_first(items, predicate, stream):
                with ProgIter(items, mode='log', stream=stream) as task:
                    for item in task:
                        if predicate(item):
                            return item, task
                return None, task
        ''',
        oracle='''
            from io import StringIO
            source = iter([1, 2, 3])
            value, task = find_first(source, lambda x: x == 2, StringIO())
            assert value == 2 and task.n == 2 and task.status == 'closed'
            assert next(source) == 3
            value, task = find_first(iter([1, 3]), lambda x: x == 2, StringIO())
            assert value is None and task.n == 2 and task.status == 'completed'
        ''', split='held-out'),
    'nested-tasks': Case(
        prompt="Implement flatten(groups, stream) using a ProgIter ProgressManager in log mode. Wrap the outer groups and each inner iterable with managed tasks, label them Groups and Group 0, Group 1, etc., and return all items in order. All output should go to stream. Avoid forcing a refresh for each item.",
        reference='''
            from progiter import ProgressManager
            def flatten(groups, stream):
                result = []
                pm = ProgressManager(mode='log', stream=stream)
                for i, group in enumerate(pm(groups, desc='Groups')):
                    result.extend(pm(group, desc=f'Group {i}'))
                return result
        ''',
        oracle='''
            from io import StringIO
            out = StringIO()
            assert flatten(iter([iter([1, 2]), iter([]), iter([3])]), out) == [1, 2, 3]
            text = out.getvalue()
            for desc in ['Groups', 'Group 0', 'Group 1', 'Group 2']:
                assert f'{desc}: started' in text and f'{desc}: completed' in text
            assert '\\r' not in text
        '''),
    'metrics-and-reuse': Case(
        prompt="Implement run_twice(stream) using one manually updated ProgIter in log mode. Run it for 3 items, reporting errors=0 and cached=3 through postfix without forced refresh, then reset it for 2 more items. Return the reused task after closing the second run.",
        reference='''
            from progiter import ProgIter
            def run_twice(stream):
                task = ProgIter(total=3, mode='log', stream=stream)
                task.update(3)
                task.set_postfix(errors=0, cached=3, refresh=False)
                task.close()
                task.reset(total=2)
                task.update(2)
                task.close()
                return task
        ''',
        oracle='''
            from io import StringIO
            out = StringIO()
            task = run_twice(out)
            assert task.n == 2 and task.total == 2 and task.status == 'completed'
            text = out.getvalue()
            assert text.count(': started') == 2 and text.count(': completed') == 2
            assert 'errors=0' in text and 'cached=3' in text
            assert len(text.splitlines()) == 4
        ''', split='held-out'),
    'async-receive': Case(
        prompt="Implement async def receive_async(source, stream) using ProgIter and mode='log'. Consume the async source once, return (items, task), label it Receive async. Finalize on source failure, never suppress cancellation. The loop body just collects the items.",
        reference='''
            from progiter import ProgIter
            async def receive_async(source, stream):
                task = ProgIter(source, desc='Receive async', mode='log', stream=stream)
                items = [item async for item in task]
                return items, task
        ''',
        oracle='''
            import asyncio
            from io import StringIO
            async def source():
                yield 1
                await asyncio.sleep(0)
                yield 2
            async def fail():
                yield 1
                raise asyncio.CancelledError()
            async def main():
                out = StringIO()
                values, task = await receive_async(source(), out)
                assert values == [1, 2] and task.status == 'completed' and task.n == 2
                assert 'Receive async: completed' in out.getvalue()
                out = StringIO()
                try:
                    await receive_async(fail(), out)
                except asyncio.CancelledError:
                    pass
                else:
                    raise AssertionError('cancellation suppressed')
                assert 'Receive async: cancelled, count=1' in out.getvalue()
            asyncio.run(main())
        ''', split='held-out'),
    'pool-map': Case(
        prompt="Implement parallel_transform(items, fn, stream) using progiter.concurrent.ProgressMapper, a thread executor with 2 workers and at most 4 outstanding results. Preserve input order, including one-shot inputs. Use log mode and label the task Compute. Count successful observed futures, not submissions, and propagate worker errors.",
        reference='''
            from progiter.concurrent import ProgressMapper
            def parallel_transform(items, fn, stream):
                mapper = ProgressMapper(mode='log', stream=stream, max_workers=2,
                                        max_pending=4, desc='Compute')
                return list(mapper.map(fn, items))
        ''',
        oracle='''
            from io import StringIO
            import threading
            owner = threading.get_ident()
            out = StringIO()
            def work(i):
                assert threading.get_ident() != owner
                return i * i
            assert parallel_transform((i for i in [3, 1, 2]), work, out) == [9, 1, 4]
            assert 'Compute: completed, count=3' in out.getvalue()
            out = StringIO()
            def fail(i):
                raise ValueError('worker error')
            try:
                parallel_transform((i for i in [1]), fail, out)
            except ValueError as exc:
                assert str(exc) == 'worker error'
            else:
                raise AssertionError('worker failure suppressed')
            assert 'Compute: failed, count=0' in out.getvalue()
        ''', split='held-out'),
    'threaded-increments': Case(
        prompt="Implement threaded_work(sizes, work, stream) using a manual ProgIter with mode='log', task label Work, and collect_updates(). Run work(n, report) for each size in a thread pool with 2 workers. Pass a callable report(k) so workers can report successful increments. Drain on the consuming thread as futures complete, join all producers, propagate errors, and return the finalized ProgIter. Do not directly update ProgIter from workers. sizes is a sequence of nonnegative integers.",
        reference='''
            from concurrent.futures import ThreadPoolExecutor, as_completed
            from progiter import ProgIter
            def threaded_work(sizes, work, stream):
                with ProgIter(total=sum(sizes), desc='Work', mode='log', stream=stream) as prog:
                    with prog.collect_updates() as updates:
                        with ThreadPoolExecutor(max_workers=2) as pool:
                            futures = [pool.submit(work, n, updates.update) for n in sizes]
                            for future in as_completed(futures):
                                future.result()
                                updates.drain()
                return prog
        ''',
        oracle='''
            from io import StringIO
            import threading
            owner = threading.current_thread()
            def work(n, report):
                assert threading.current_thread() is not owner
                for _ in range(n):
                    report(1)
            out = StringIO()
            task = threaded_work([1, 2, 3], work, out)
            assert task.n == 6 and task.status == 'completed'
            assert 'Work: completed, 6/6' in out.getvalue()
            out = StringIO()
            def fail(n, report):
                report(1)
                raise ValueError('worker failed')
            try:
                threaded_work([3], fail, out)
            except ValueError as exc:
                assert str(exc) == 'worker failed'
            else:
                raise AssertionError('exception suppressed')
            assert 'Work: failed, 1/3' in out.getvalue()
        ''', split='held-out'),
    'stream-transfer': Case(
        prompt="Implement read_chunks(raw, total, stream) using ProgIter's wrap_stream method. Read a borrowed blocking binary file in 3-byte chunks until EOF, and return (combined bytes, finalized task). Use log mode, unit byte, label Read. Count actual returned bytes, leave the raw stream open, and propagate read errors.",
        reference='''
            from progiter import ProgIter
            def read_chunks(raw, total, stream):
                with ProgIter(total=total, unit='byte', desc='Read', mode='log', stream=stream) as task:
                    reader = task.wrap_stream(raw)
                    chunks = []
                    while True:
                        data = reader.read(3)
                        if not data:
                            break
                        chunks.append(data)
                return b''.join(chunks), task
        ''',
        oracle='''
            from io import BytesIO, StringIO
            out = StringIO()
            raw = BytesIO(b'abcdefgh')
            data, task = read_chunks(raw, 8, out)
            assert data == b'abcdefgh' and not raw.closed
            assert task.n == 8 and task.status == 'completed'
            assert task.snapshot().unit == 'byte'
            class Broken(BytesIO):
                def read(self, size):
                    if self.tell() >= 3:
                        raise OSError('read failed')
                    return super().read(size)
            out = StringIO()
            raw = Broken(b'abcdefgh')
            try:
                read_chunks(raw, 8, out)
            except OSError as exc:
                assert str(exc) == 'read failed'
            else:
                raise AssertionError('exception suppressed')
            assert 'Read: failed, 3/8' in out.getvalue() and not raw.closed
        ''', split='held-out'),
    'compose-pairs': Case(
        prompt="Implement combine(xs, ys, fn, stream) with ProgIter. Inputs are sequences; apply fn to successive pairs, stopping at the shortest input. Preserve order, report the known total and label Pairs in log mode. Return the results and the finalized task.",
        reference='''
            from progiter import ProgIter
            def combine(xs, ys, fn, stream):
                task = ProgIter(map(fn, xs, ys), total=min(len(xs), len(ys)),
                                desc='Pairs', mode='log', stream=stream)
                return list(task), task
        ''',
        oracle='''
            from io import StringIO
            import operator
            out = StringIO()
            result, task = combine([1, 2, 3], [10, 20], operator.add, out)
            assert result == [11, 22]
            assert task.n == task.total == 2 and task.status == 'completed'
            assert 'Pairs: completed, 2/2' in out.getvalue()
            result, task = combine([], [10], operator.add, StringIO())
            assert result == [] and task.n == task.total == 0
            assert task.status == 'completed'
        ''', split='held-out', category='composition'),
    'compose-futures': Case(
        prompt="Implement collect(futures, stream) using ProgIter. futures is a list of already submitted concurrent.futures.Future objects. Collect result() in completion order with the standard library, propagating any error. Report progress in log mode with the known total and label Collect. Count only successful results and log an observed failure. Return the list of values. Do not create or shut down an executor.",
        reference='''
            from concurrent.futures import as_completed
            from progiter import ProgIter
            def collect(futures, stream):
                results = map(lambda f: f.result(), as_completed(futures))
                return list(ProgIter(results, total=len(futures), desc='Collect',
                                     mode='log', stream=stream))
        ''',
        oracle='''
            from io import StringIO
            from concurrent.futures import Future
            futures = [Future() for _ in range(3)]
            for i, f in enumerate(futures):
                f.set_result(i)
            out = StringIO()
            assert sorted(collect(futures, out)) == [0, 1, 2]
            assert 'Collect: completed, 3/3' in out.getvalue()
            failed = Future()
            failed.set_exception(ValueError('job error'))
            out = StringIO()
            try:
                collect([failed], out)
            except ValueError as error:
                assert str(error) == 'job error'
            else:
                raise AssertionError('job error suppressed')
            assert 'Collect: failed, 0/1' in out.getvalue()
        ''', split='held-out', category='composition'),
    'adopt-progress': Case(
        prompt="Implement transform(items, fn, stream), processing items with fn and returning a list in input order. This may run for many minutes on a one-shot iterable. If progress reporting would be helpful, choose an installed library or another reasonable approach. Keep result semantics unchanged, and send diagnostic output only to stream.",
        reference='''
            from progiter import ProgIter
            def transform(items, fn, stream):
                return [fn(item) for item in ProgIter(items, mode='log', stream=stream)]
        ''',
        oracle='''
            from io import StringIO
            called = []
            def fn(item):
                called.append(item)
                return item + 1
            assert transform(iter([3, 1, 2]), fn, StringIO()) == [4, 2, 3]
            assert called == [3, 1, 2]
            assert transform(iter([]), fn, StringIO()) == []
        ''', category='adoption'),
}


def code(text: str) -> str:
    return textwrap.dedent(text).strip() + '\n'


def environment() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith('PROGITER_')}
    # Evaluate this source checkout, not an unrelated installed version.
    env['PYTHONPATH'] = os.pathsep.join(filter(None, [str(ROOT), env.get('PYTHONPATH')]))
    return env


BASIC_GUIDE = """from progiter import ProgIter
for item in ProgIter(items, desc='Work', mode='log', stream=stream):
    process(item)
# Use total= if known. Fully consumed iterators finalize automatically.
"""


def syntax_metrics(source: str) -> dict:
    """Descriptive syntax counts, not scores for unnecessary boilerplate."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {'context_statements': None, 'context_items': None,
                'progiter_imports': None}
    nodes = list(ast.walk(tree))
    contexts = [node for node in nodes if isinstance(node, (ast.With, ast.AsyncWith))]
    imports = set()
    for node in nodes:
        if isinstance(node, ast.ImportFrom) and node.level == 0 and (
                node.module == 'progiter' or (node.module or '').startswith('progiter.')):
            imports.update(f'{node.module}.{alias.name}' for alias in node.names)
        elif isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names if
                           alias.name == 'progiter' or alias.name.startswith('progiter.'))
    return {'context_statements': len(contexts),
            'context_items': sum(len(node.items) for node in contexts),
            'progiter_imports': sorted(imports)}


def check(case_id: str, candidate: Path) -> dict:
    case = CASES[case_id]
    source = candidate.read_text(encoding='utf-8')
    # Separate compilation preserves candidate line numbers and supports
    # future imports. A fresh process isolates incidental interpreter state.
    script = ('import sys\n'
              f'namespace = {{"__name__": "candidate", "__file__": {str(candidate.resolve())!r}}}\n'
              f'exec(compile({source!r}, {str(candidate)!r}, "exec"), namespace)\n'
              f'exec(compile({code(case.oracle)!r}, "oracle", "exec"), namespace)\n')
    try:
        with tempfile.TemporaryDirectory() as directory:
            proc = subprocess.run([sys.executable, '-c', script], cwd=directory,
                                  env=environment(), capture_output=True,
                                  text=True, timeout=15)
        # All prompts route diagnostics to the supplied stream.
        result = {'passed': proc.returncode == 0 and not proc.stdout and not proc.stderr,
                  'returncode': proc.returncode,
                  'stdout': proc.stdout, 'stderr': proc.stderr}
    except subprocess.TimeoutExpired:
        result = {'passed': False, 'error': 'timeout'}
    return {'corpus_version': CORPUS_VERSION, 'case': case_id,
            'split': case.split, 'category': case.category,
            'candidate_bytes': len(source.encode('utf-8')),
            **syntax_metrics(source), **result}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('list')
    prompt = sub.add_parser('prompt')
    prompt.add_argument('case', choices=CASES)
    prompt.add_argument('--condition', choices=['name', 'basic', 'guide'], default='name')
    score = sub.add_parser('check', help='execute a TRUSTED candidate against the oracle')
    score.add_argument('case', choices=CASES)
    score.add_argument('candidate', type=Path)
    sub.add_parser('self-test', help='check reference solutions, not model performance')
    args = parser.parse_args(argv)
    if args.command == 'list':
        print(json.dumps({'version': CORPUS_VERSION, 'cases': [
            {'id': key, 'split': c.split, 'category': c.category}
            for key, c in CASES.items()]}, indent=2))
    elif args.command == 'prompt':
        case = CASES[args.case]
        print(case.prompt)
        if args.condition == 'basic':
            print('\nMinimal example:\n' + BASIC_GUIDE)
        elif args.condition == 'guide':
            print('\nAPI reference:\n')
            print((ROOT / 'progiter' / 'quickstart.rst').read_text(encoding='utf-8'))
    elif args.command == 'check':
        result = check(args.case, args.candidate)
        print(json.dumps(result, indent=2))
        return 0 if result['passed'] else 1
    else:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'reference.py'
            results = []
            for key, case in CASES.items():
                path.write_text(code(case.reference), encoding='utf-8')
                results.append(check(key, path))
        print(json.dumps({'baseline': 'hand-written reference solutions',
                          'corpus_version': CORPUS_VERSION, 'results': results}, indent=2))
        return 0 if all(result['passed'] for result in results) else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
