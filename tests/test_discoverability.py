"""Run the actual published examples, not a parallel set of copies."""
import inspect
import os
from pathlib import Path
import subprocess
import sys
import textwrap
from importlib.resources import files
from typing import get_type_hints, get_args, get_origin

import pytest

from progiter import ProgIter, ProgressManager, __version__
from progiter.manager import ManagedProgIter


GUIDE = files('progiter').joinpath('quickstart.rst').read_text(encoding='utf-8')
README = Path(__file__).resolve().parents[1] / 'README.rst'


def python_blocks(text):
    """Extract standalone RST Python code directives with their source lines."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == '.. code:: python':
            block = []
            for next_line in lines[i + 1:]:
                if next_line and not next_line[0].isspace():
                    break
                block.append(next_line)
            code = textwrap.dedent('\n'.join(block)).strip()
            assert code, f'Empty Python example at line {i + 1}'
            yield i + 1, code


def _examples():
    for name, contents in [('guide', GUIDE), ('README', README.read_text(encoding='utf-8'))]:
        for line, code in python_blocks(contents):
            yield pytest.param(name, line, code, id=f'{name}:{line}')


@pytest.fixture(autouse=True)
def clean_progress_env(monkeypatch):
    for key in os.environ.copy():
        if key.startswith('PROGITER_'):
            monkeypatch.delenv(key)


@pytest.mark.parametrize('name,line,code', list(_examples()))
def test_published_example(name, line, code):
    exec(compile(code, f'{name}:{line}', 'exec'), {'__name__': '__main__'})


def cli(*args):
    return subprocess.run([sys.executable, '-m', 'progiter', *args],
                          capture_output=True, text=True, check=True, timeout=15)


def test_cli_discovery():
    assert '--examples' in cli('--help').stdout
    assert cli('--version').stdout.strip() == __version__
    assert cli('--examples').stdout == GUIDE
    assert cli().stdout == cli('--help').stdout
    assert cli('--examples').stderr == ''


def test_public_signatures_and_typing():
    assert get_origin(ProgIter[int]) is ProgIter
    t = get_args(get_type_hints(ProgIter.__iter__)['return'])[0]
    assert ProgIter.__parameters__ == (t,)
    expected = ['self', 'iterable', 'total', 'desc', 'transient', 'spinner', 'verbose', 'kw']
    for factory in [ProgressManager.progiter, ProgressManager.new, ProgressManager.__call__]:
        assert list(inspect.signature(factory).parameters) == expected
        ret = get_type_hints(factory)['return']
        assert get_origin(ret) is ManagedProgIter
        assert get_args(ret)[0] is t
    assert inspect.signature(ProgIter.set_postfix).parameters['refresh'].default is True


def test_typed_task_methods():
    with ProgressManager(backend='none', measure=True) as pm:
        for make in [pm.progiter, pm.new, pm]:
            # Historical positional order must stay unchanged.
            with make(['a', 'b'], 2, 'Letters', False, False, None) as task:
                assert list(task) == ['a', 'b']
            assert task.n == 2 and task.status == 'completed'
