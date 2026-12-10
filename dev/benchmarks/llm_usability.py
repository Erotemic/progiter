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
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass


CORPUS_VERSION = 2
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
                with ProgressManager(mode='log', stream=stream) as pm:
                    for i, group in enumerate(pm.progiter(groups, desc='Groups')):
                        result.extend(pm.progiter(group, desc=f'Group {i}'))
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
                with ProgIter(total=3, mode='log', stream=stream) as task:
                    task.update(3)
                    task.set_postfix(errors=0, cached=3, refresh=False)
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
        prompt="Implement async def receive_async(source, stream) using ProgIter and mode='log'. Consume the async source once, return (items, task), label it Receive async. Finalize on source or body failure, never suppress cancellation.",
        reference='''
            from progiter import ProgIter
            async def receive_async(source, stream):
                async with ProgIter(source, desc='Receive async', mode='log', stream=stream) as task:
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
        prompt="Implement parallel_transform(items, fn, stream) using ProgressManager.map, a thread executor with 2 workers and at most 4 outstanding results. Preserve input order, including one-shot inputs. Use log mode and label the task Compute. Count successful observed futures, not submissions, and propagate worker errors.",
        reference='''
            from progiter import ProgressManager
            def parallel_transform(items, fn, stream):
                with ProgressManager(mode='log', stream=stream) as pm:
                    return list(pm.map(fn, items, max_workers=2, max_pending=4, desc='Compute'))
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
            'candidate_bytes': len(source.encode('utf-8')), **result}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('list')
    prompt = sub.add_parser('prompt')
    prompt.add_argument('case', choices=CASES)
    prompt.add_argument('--condition', choices=['name', 'guide'], default='name')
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
        if args.condition == 'guide':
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
