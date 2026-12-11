"""3.0 default presentation and explicit legacy escape hatches."""
import os
from io import StringIO
import subprocess
import sys

import pytest
from progiter import ProgIter, ProgressManager


class Tty(StringIO):
    def isatty(self):
        return True


class BrokenTty(StringIO):
    def isatty(self):
        raise OSError('closed terminal query')


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for key in list(os.environ):
        if key.startswith('PROGITER_') or key == 'TERM':
            monkeypatch.delenv(key)


@pytest.mark.parametrize('stream_type, expected', [(StringIO, 'log'), (BrokenTty, 'log'), (Tty, 'terminal')])
def test_default_presentation(stream_type, expected):
    stream = stream_type()
    p = ProgIter(range(3), stream=stream, desc='job')
    assert p.mode == expected
    assert list(p) == [0, 1, 2]
    assert p.status == 'completed'
    if expected == 'log':
        lines = stream.getvalue().splitlines()
        assert len(lines) == 2 and 'job: started' in lines[0] and 'job: completed' in lines[1]
        assert '\r' not in stream.getvalue() and '\x1b' not in stream.getvalue()


def test_manager_default_no_rich_discovery(monkeypatch):
    from progiter import manager
    def unexpected():
        raise AssertionError('default manager must not probe optional Rich')
    monkeypatch.setattr(manager, '_rich_is_available', unexpected)
    stream = StringIO()
    pm = ProgressManager(stream=stream)
    assert pm.backend_key == 'progiter'
    pm.write('before')
    p = pm(range(2), desc='task')
    assert p.mode == 'log'
    assert list(p) == [0, 1]
    assert pm(stream=Tty()).mode == 'terminal'
    assert 'Info: before' in stream.getvalue()
    pm.stop()


def test_legacy_manager_selection(monkeypatch):
    from progiter import manager
    monkeypatch.setattr(manager, '_rich_is_available', lambda: False)
    for options in [dict(backend='auto'), dict(backend='progiter'), dict(auto_policy='tty')]:
        pm = ProgressManager(stream=StringIO(), **options)
        assert pm.backend_key == 'progiter'
        assert pm().mode == 'legacy'
        pm.stop()
    pm = ProgressManager(backend='auto', mode='auto', stream=StringIO())
    assert pm().mode == 'log'
    pm.stop()


def test_environment_and_explicit_precedence(monkeypatch):
    monkeypatch.setenv('PROGITER_MODE', 'legacy')
    assert ProgIter(stream=StringIO()).mode == 'legacy'
    assert ProgIter(stream=StringIO(), mode='auto').mode == 'log'
    pm = ProgressManager(stream=StringIO())
    assert pm().mode == 'legacy'
    assert pm(mode='auto').mode == 'log'
    pm.stop()
    monkeypatch.setenv('TERM', 'dumb')
    assert ProgIter(stream=Tty(), mode='auto').mode == 'log'
    monkeypatch.setenv('PROGITER_MODE', 'rich')
    with pytest.raises(ValueError, match='ProgressManager'):
        ProgIter()
    assert ProgressManager(backend='progiter')().mode == 'legacy'
    with pytest.raises(ValueError, match='conflicts'):
        ProgressManager(backend='progiter', mode='rich')
    monkeypatch.setenv('PROGITER_DISABLE', '1')
    assert not ProgIter(mode='auto').enabled
    assert ProgressManager(mode='auto').backend_key == 'none'


def test_default_pipe():
    output = subprocess.check_output([sys.executable, '-c',
        'from progiter import ProgIter; list(ProgIter(range(3), desc="pipe"))'])
    output = output.replace(b'\r\n', b'\n')
    assert b'pipe: started' in output and b'pipe: completed' in output
    assert b'\r' not in output and b'\x1b' not in output


def test_default_sparse_events_and_legacy_escape():
    events = []
    p = ProgIter(total=3, time_thresh=0, stream=StringIO(), timer=lambda: 0.0,
                 event_sink=events.append)
    p.update(1)
    p.update(2)
    p.close()
    assert [e.event for e in events] == ['start', 'terminal']
    events.clear()
    p = ProgIter(total=3, time_thresh=0, stream=StringIO(), timer=lambda: 0.0,
                 event_sink=events.append, mode='legacy')
    p.update(1)
    p.update(2)
    p.close()
    assert [e.event for e in events][0] == 'start'
    assert 'progress' in [e.event for e in events]
    assert events[-1].event == 'terminal'
