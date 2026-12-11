"""Prepare, collect, and explicitly score a versioned ProgIter agent campaign.

The runner command receives one prompt on stdin and emits its answer on stdout.
Collection never executes generated code. Scoring requires --execute-trusted:
existing executable oracles are NOT a security sandbox. Use a disposable,
credential-free environment for untrusted model-generated code.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

import llm_usability as corpus

ROOT = Path(__file__).resolve().parents[2]
CONDITIONS = ('name', 'basic', 'guide')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def prompt_text(case, condition):
    prompt = case.prompt
    if condition == 'basic':
        prompt += '\n\nMinimal example:\n' + corpus.BASIC_GUIDE
    elif condition == 'guide':
        prompt += '\n\nAPI reference:\n' + (ROOT / 'progiter/quickstart.rst').read_text(encoding='utf-8')
    return prompt + '\n\nReturn only complete executable Python source for the requested functions.\n'


def prepare(args):
    if args.repeat < 1:
        raise ValueError('repeat must be positive')
    config = json.loads(args.config)
    if not isinstance(config, dict):
        raise ValueError('config must be a JSON object')
    args.directory.mkdir(parents=True, exist_ok=False)
    tasks = []
    for key, case in corpus.CASES.items():
        if args.split != 'all' and args.split != case.split:
            continue
        for condition in args.condition:
            for i in range(args.repeat):
                name = f'{key}--{condition}--{i:03d}'
                path = args.directory / name
                path.mkdir()
                prompt = prompt_text(case, condition).encode('utf-8')
                (path / 'prompt.txt').write_bytes(prompt)
                tasks.append(dict(id=name, case=key, split=case.split, category=case.category,
                                  condition=condition, repeat=i, prompt_sha256=sha(prompt)))
    write_json(args.directory / 'manifest.json', dict(schema_version=1, corpus_version=corpus.CORPUS_VERSION,
               corpus_sha256=sha(Path(corpus.__file__).read_bytes()),
               guide_sha256=sha((ROOT / 'progiter/quickstart.rst').read_bytes()),
               model=args.model, configuration=config, tasks=tasks))
    print(f'Prepared {len(tasks)} prompts in {args.directory}')


def read_manifest(directory):
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['corpus_version'] != corpus.CORPUS_VERSION or manifest['corpus_sha256'] != sha(Path(corpus.__file__).read_bytes()):
        raise ValueError('Corpus changed; use the source revision that prepared this campaign')
    if manifest['guide_sha256'] != sha((ROOT / 'progiter/quickstart.rst').read_bytes()):
        raise ValueError('Guide changed; use the original source revision')
    for task in manifest['tasks']:
        expected = f'{task["case"]}--{task["condition"]}--{task["repeat"]:03d}'
        if (task['id'] != expected or task['case'] not in corpus.CASES
                or task['condition'] not in CONDITIONS):
            raise ValueError('Invalid task identifier')
        prompt = (directory / task['id'] / 'prompt.txt').read_bytes()
        if sha(prompt) != task['prompt_sha256']:
            raise ValueError('Prompt changed: ' + task['id'])
    return manifest


def collect(args):
    manifest = read_manifest(args.directory)
    command = args.runner
    if command and command[0] == '--':
        command = command[1:]
    if not command:
        raise ValueError('Provide a runner executable after --')
    failures = 0
    for task in manifest['tasks']:
        path = args.directory / task['id']
        # Never overwrite raw answers, including failed or externally recorded ones.
        if (path / 'response.txt').exists():
            continue
        start = time.monotonic()
        try:
            result = subprocess.run(command, input=(path / 'prompt.txt').read_bytes(),
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=args.timeout)
            response, stderr, returncode = result.stdout, result.stderr, result.returncode
            error = None
        except subprocess.TimeoutExpired as exc:
            response, stderr, returncode = exc.stdout or b'', exc.stderr or b'', None
            error = 'timeout'
        (path / 'response.txt').write_bytes(response)
        (path / 'runner-stderr.txt').write_bytes(stderr)
        write_json(path / 'collection.json', dict(returncode=returncode, error=error,
                   elapsed_seconds=time.monotonic() - start, response_sha256=sha(response),
                   runner_executable=command[0], runner_argv_sha256=sha(json.dumps(command).encode())))
        failures += returncode != 0
        print(f'{task["id"]}: {returncode if error is None else error}', flush=True)
    return 1 if failures else 0


def extract(response):
    """Accept bare Python or exactly one Python/plain Markdown fenced block."""
    text = response.decode('utf-8').strip()
    try:
        ast.parse(text)
    except SyntaxError:
        blocks = re.findall(r'(?ms)^```(?:python|py)?[ \t]*\r?\n(.*?)^```[ \t]*$', text)
        if len(blocks) != 1 or text.count('```') != 2:
            raise ValueError('Expected one unambiguous Python code block or bare source')
        text = blocks[0]
        ast.parse(text)
    return text.rstrip() + '\n'


def score(args):
    if not args.execute_trusted:
        raise ValueError('Scoring executes generated code; use --execute-trusted only in an appropriate environment')
    manifest = read_manifest(args.directory)
    results = []
    for task in manifest['tasks']:
        path = args.directory / task['id']
        record = dict(task, passed=False)
        try:
            raw = (path / 'response.txt').read_bytes()
            record['response_sha256'] = sha(raw)
            if (path / 'collection.json').is_file():
                collection = json.loads((path / 'collection.json').read_text(encoding='utf-8'))
                if collection['response_sha256'] != record['response_sha256'] or collection['returncode'] != 0:
                    raise ValueError('Collection failed or response changed')
            candidate = extract(raw).encode('utf-8')
            (path / 'candidate.py').write_bytes(candidate)
            record['candidate_sha256'] = sha(candidate)
            record.update(corpus.check(task['case'], path / 'candidate.py'))
        except (OSError, UnicodeError, ValueError, SyntaxError) as ex:
            record['error'] = str(ex)
        results.append(record)
    groups = {}
    for row in results:
        key = f'{row["split"]}/{row["condition"]}'
        group = groups.setdefault(key, dict(passed=0, attempted=0, planned=0))
        group['planned'] += 1
        group['attempted'] += 'response_sha256' in row
        group['passed'] += bool(row['passed'])
    write_json(args.directory / 'scores.json', dict(model=manifest['model'], configuration=manifest['configuration'],
               corpus_version=manifest['corpus_version'], summary=groups, results=results))
    print(json.dumps(groups, indent=2))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('prepare')
    p.add_argument('directory', type=Path)
    p.add_argument('--model', required=True, help='Exact model identifier, not a generic family')
    p.add_argument('--config', default='{}', help='JSON inference configuration (do not put secrets here)')
    p.add_argument('--split', choices=['development', 'held-out', 'all'], default='all')
    p.add_argument('--condition', nargs='+', choices=CONDITIONS, default=list(CONDITIONS))
    p.add_argument('--repeat', type=int, default=1)
    c = sub.add_parser('collect')
    c.add_argument('--timeout', type=float, default=300)
    c.add_argument('directory', type=Path)
    c.add_argument('runner', nargs=argparse.REMAINDER)
    s = sub.add_parser('score')
    s.add_argument('directory', type=Path)
    s.add_argument('--execute-trusted', action='store_true')
    args = parser.parse_args()
    if args.command == 'prepare':
        prepare(args)
        return 0
    if args.command == 'collect':
        return collect(args)
    return score(args)


if __name__ == '__main__':
    raise SystemExit(main())
