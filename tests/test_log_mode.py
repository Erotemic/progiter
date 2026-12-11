"""Agent-friendly append-only records and configuration contract (M3)."""
from io import BytesIO, StringIO, TextIOWrapper
import os
import subprocess
import sys

import pytest

from progiter import ProgIter, ProgressManager


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ('PROGITER_MODE', 'PROGITER_DISABLE', 'PROGITER_MIN_INTERVAL',
                 'PROGITER_MAX_INTERVAL', 'TERM'):
        monkeypatch.delenv(name, raising=False)


def make(**kw):
    defaults = dict(mode='log', total=100, stream=StringIO(), timer=Clock(),
                    time_thresh=0)
    defaults.update(kw)
    return ProgIter(**defaults)


def records(p):
    text = p.stream.getvalue()
    assert '\x1b' not in text and '\r' not in text
    assert not text or text.endswith('\n')
    return text.splitlines()


def test_fast_work_is_two_records():
    p = make(iterable=range(100), desc='fast', verbose=3)
    assert list(p) == list(range(100))
    lines = records(p)
    assert len(lines) == 2
    assert lines[0].startswith('fast: started, 0/100, 0%')
    assert lines[-1].startswith('fast: completed, 100/100, 100%')
    p.close()
    p.refresh()
    p.display_message()
    assert records(p) == lines


@pytest.mark.parametrize('error, status', [(ValueError, 'failed'),
                                            (KeyboardInterrupt, 'cancelled')])
def test_observed_exception(error, status):
    p = make(desc='task')
    with pytest.raises(error, match='private exception'):
        with p:
            p.update(10)
            raise error('private exception')
    assert p.status == status
    assert len(records(p)) == 2
    assert records(p)[-1].startswith(f'task: {status}, 10/100')
    assert 'private exception' not in p.stream.getvalue()
    assert 'ETA=' not in records(p)[-1]


def test_early_close_and_reset():
    p = make(iterable=range(100))
    iterator = iter(p)
    next(iterator)
    iterator.close()
    assert records(p)[-1].startswith('Progress: closed, 1/100')
    p.reset()
    list(p)
    lines = records(p)
    assert len(lines) == 4
    assert lines[2].startswith('Progress: started, 0/100')
    assert lines[3].startswith('Progress: completed, 100/100')


def test_unstarted_close_remains_silent():
    p = make()
    p.close()
    assert records(p) == []


def test_milestones_and_minimum_gap():
    clock = Clock()
    p = make(timer=clock, total=1000, min_interval=10, max_interval=60)
    p.begin()
    for i in range(1, 101):
        clock.now = i
        p.update(10)
    p.end()
    lines = records(p)
    assert len(lines) == 12
    for i, line in enumerate(lines[1:-1], 1):
        assert f'{100*i}/1000' in line
        assert f'elapsed={10*i}s' in line
    assert lines[-1].startswith('Progress: completed')


def test_max_interval_with_cooperative_idle_observations():
    clock = Clock()
    p = make(timer=clock, min_interval=10, max_interval=60, time_thresh=2)
    p.begin()
    clock.now = 30
    p.update(0)
    assert len(records(p)) == 1
    clock.now = 60
    p.update(0)
    assert len(records(p)) == 2
    assert 'elapsed=60s' in records(p)[-1]
    assert 'no count change since previous report' in records(p)[-1]
    clock.now = 65
    p.update(1)
    assert len(records(p)) == 2
    clock.now = 70
    p.update(1)
    assert len(records(p)) == 3  # ETA becomes available.
    clock.now = 130
    p.update(0)
    assert 'no count change' in records(p)[-1]
    assert 'ETA=' not in records(p)[-1] and 'rate=' not in records(p)[-1]
    assert p.n == 2
    assert p._snapshot().rate > 0  # Idle observation did not corrupt the window.
    p.close()


def test_eta_revisions_and_dynamic_total():
    clock = Clock()
    p = make(timer=clock, total=10000, min_interval=10, max_interval=60)
    p.begin()
    clock.now = 10
    p.update(10)
    assert len(records(p)) == 2
    clock.now = 20
    p.update(10)
    assert len(records(p)) == 2  # Normal countdown, same predicted finish.
    clock.now = 30
    p.update(100)
    assert len(records(p)) == 3  # Same decile, materially changed ETA.
    p.total = 20000
    clock.now = 40
    p.update(1)
    assert '121/20000' in records(p)[-1]
    p.total = None
    p.refresh()
    assert 'count=121' in records(p)[-1]
    p.end()
    assert p.status == 'completed'


def test_unknown_total_and_flags():
    clock = Clock()
    p = make(timer=clock, total=None, show_times=False, min_interval=10)
    p.begin()
    clock.now = 10
    p.update(3)
    clock.now = 11
    p.update(1)
    p.end()
    assert records(p) == ['Progress: started, count=0',
                          'Progress: running, count=3',
                          'Progress: completed, count=4']


def test_explicit_refresh_and_force_bypass_minimum():
    p = make()
    p.begin()
    p.update(1)
    p.set_postfix(errors=3)
    p.step(1, force=True)
    assert len(records(p)) == 3
    assert 'errors=3' in records(p)[-1]
    p.close()


def test_sanitization_and_lazy_extra():
    calls = []
    p = make(desc='my\njob\r\x1b[31m\u2028\u202e' + 'x' * 1000)
    def extra():
        calls.append(1)
        return 'key=\x00\n' + 'y' * 1000
    p.set_extra(extra)
    list(p(range(100)))
    lines = records(p)
    assert len(lines) == 2 and len(calls) == 2
    assert all(len(line) < 400 for line in lines)
    assert all(not any(c in line for c in '\x00\u2028\u202e') for line in lines)
    assert all('...' in line for line in lines)


def test_ascii_stream():
    raw = BytesIO()
    stream = TextIOWrapper(raw, encoding='ascii')
    p = make(desc='café', stream=stream)
    p.update(100)
    p.close()
    assert b'caf\\xe9: completed' in raw.getvalue()
    assert not stream.closed


def test_auto_mode_default_and_legacy_opt_in(monkeypatch):
    class Tty(StringIO):
        def isatty(self):
            return True
    monkeypatch.delenv('PROGITER_MODE', raising=False)
    monkeypatch.delenv('TERM', raising=False)
    assert ProgIter(stream=StringIO()).mode == 'log'
    assert ProgIter(stream=Tty()).mode == 'terminal'
    assert ProgIter(stream=StringIO(), mode='auto').mode == 'log'
    assert ProgIter(stream=Tty(), mode='auto').mode == 'terminal'
    monkeypatch.setenv('TERM', 'dumb')
    assert ProgIter(stream=Tty(), mode='auto').mode == 'log'
    monkeypatch.setenv('PROGITER_MODE', 'log')
    assert ProgIter(stream=Tty()).mode == 'log'
    assert ProgIter(stream=StringIO(), mode='legacy').mode == 'legacy'


def test_manager_precedence(monkeypatch):
    monkeypatch.setenv('PROGITER_MODE', 'log')
    monkeypatch.setenv('PROGITER_MIN_INTERVAL', '20')
    monkeypatch.setenv('PROGITER_MAX_INTERVAL', '90')
    p = ProgIter()
    assert p._log_policy.min_interval == 20
    assert p._log_policy.max_interval == 90
    pm = ProgressManager(stream=StringIO(), min_interval=30)
    assert pm.backend_key == 'progiter'
    p = pm.progiter(min_interval=5)
    assert p._log_policy.min_interval == 5
    assert p._log_policy.max_interval == 90
    assert pm.progiter()._log_policy.min_interval == 30
    assert pm.progiter(mode='legacy').mode == 'legacy'
    pm.stop()
    assert ProgressManager(backend='none').progiter()._log_policy is None
    pm = ProgressManager(mode='legacy')
    assert pm.backend_key == 'progiter'
    assert pm.progiter().mode == 'legacy'
    pm.stop()


def test_global_disable(monkeypatch):
    monkeypatch.setenv('PROGITER_DISABLE', 'true')
    p = make(iterable=range(3), enabled=True, verbose=3)
    assert type(iter(p)) is type(iter(range(3)))
    assert list(p) == [0, 1, 2] and p.n == 0 and records(p) == []
    pm = ProgressManager(backend='rich', enabled=True)
    assert pm.backend_key == 'none'
    assert not pm.progiter(enabled=True).enabled


@pytest.mark.parametrize('key,value', [('PROGITER_MODE', 'invalid-mode'),
                                        ('PROGITER_DISABLE', 'maybe'),
                                        ('PROGITER_MIN_INTERVAL', 'nan'),
                                        ('PROGITER_MIN_INTERVAL', '-1'),
                                        ('PROGITER_MAX_INTERVAL', 'inf'),
                                        ('PROGITER_MAX_INTERVAL', '0'),
                                        ('PROGITER_MAX_INTERVAL', '2')])
def test_invalid_configuration(monkeypatch, key, value):
    monkeypatch.setenv('PROGITER_MODE', 'log')
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        ProgIter()


def test_nested_log_tasks_and_info():
    stream = StringIO()
    with ProgressManager(mode='log', stream=stream) as pm:
        pm.update_info('before\nwork')
        with pm.progiter(total=2, desc='outer') as outer:
            with pm.progiter(total=1, desc='inner') as inner:
                pm.update_info('during\rwork')
                inner.update()
            outer.update(2)
    assert stream.getvalue().splitlines()[0] == 'Info: before work'
    assert 'Info: during work' in stream.getvalue()
    assert 'inner: completed, 1/1' in stream.getvalue()
    assert 'outer: completed, 2/2' in stream.getvalue()
    assert '\r' not in stream.getvalue()
    assert not stream.closed


def test_manager_manual_policy_and_finalization():
    clock = Clock()
    stream = StringIO()
    with ProgressManager(mode='log', stream=stream, refresh_policy='manual',
                         timer=clock, time_thresh=0) as pm:
        p = pm.progiter(total=100)
        p.begin()
        clock.now = 90
        p.update(20)
        assert len(records(p)) == 1
    assert records(p)[-1].startswith('Progress: closed, 20/100')


def test_rich_and_silent_ignore_environment_mode(monkeypatch):
    monkeypatch.setenv('PROGITER_MODE', 'log')
    pytest.importorskip('rich')
    stream = StringIO()
    with ProgressManager(backend='rich', stream=stream) as pm:
        p = pm.progiter(total=1)
        assert p.mode == 'rich' and p._log_policy is None
        p.update()
    with ProgressManager(backend='none', measure=True, stream=stream) as pm:
        p = pm.progiter(total=1)
        p.update()
        assert p.n == 1 and p._log_policy is None
    with pytest.raises(ValueError, match='mode'):
        ProgressManager(backend='rich', mode='log')


SCRIPT = "from progiter import ProgIter; list(ProgIter(range(3), desc='subprocess'))"


def test_subprocess_pipe():
    result = subprocess.run([sys.executable, '-c', SCRIPT], check=True,
                            capture_output=True, env={**os.environ, 'PROGITER_MODE': 'auto'})
    # Windows text stdout translates line endings to CRLF. Accept those
    # record separators, but never accept standalone carriage returns (the
    # overwrite/redraw control character we are testing against).
    output = result.stdout.replace(b'\r\n', b'\n')
    assert output.startswith(b'subprocess: started')
    assert b'subprocess: completed' in output
    assert output.endswith(b'\n')
    assert b'\r' not in output and b'\x1b' not in output
    assert not result.stderr


@pytest.mark.skipif(os.name != 'posix', reason='POSIX PTY integration')
@pytest.mark.parametrize('mode,expected', [('auto', b'\r'), ('log', b'subprocess: started')])
def test_subprocess_pty(mode, expected):
    import errno
    import pty
    import select
    import tty
    master, slave = pty.openpty()
    tty.setraw(slave)  # Observe the program's bytes, not PTY newline translation.
    child = subprocess.Popen([sys.executable, '-c', SCRIPT], stdout=slave,
                             stderr=subprocess.PIPE,
                             env={**os.environ, 'PROGITER_MODE': mode, 'TERM': 'xterm'})
    os.close(slave)
    chunks = []
    try:
        while True:
            assert select.select([master], [], [], 5)[0], 'PTY read timed out'
            try:
                data = os.read(master, 4096)
            except OSError as ex:
                if ex.errno == errno.EIO:
                    break
                raise
            if not data:
                break
            chunks.append(data)
        _, err = child.communicate(timeout=5)
        assert child.returncode == 0 and not err
    finally:
        os.close(master)
        if child.poll() is None:
            child.kill()
            child.communicate()
    output = b''.join(chunks)
    assert expected in output
    if mode == 'log':
        assert b'\r' not in output and b'\x1b' not in output


def test_hidden_eta_does_not_trigger_emission():
    clock = Clock()
    p = make(timer=clock, total=10000, show_eta=False)
    p.begin()
    clock.now = 10
    p.update(10)
    clock.now = 20
    p.update(100)
    assert len(records(p)) == 1
    p.close()


def test_log_max_interval_caps_sampling_threshold():
    clock = Clock()
    p = make(timer=clock, time_thresh=100, min_interval=0, max_interval=1)
    p.begin()
    clock.now = 1
    p.update(0)
    assert len(records(p)) == 2
    p.close()


def test_compact_short_task_retains_terminal_and_events():
    events = []
    p = make(total=3, log_compact=True, event_sink=events.append)
    with p:
        assert records(p) == []
        p.update(3)
    assert len(records(p)) == 1
    assert records(p)[0].startswith('Progress: completed, 3/3')
    assert [e.event for e in events] == ['start', 'terminal']
    p.reset()
    with p:
        assert len(records(p)) == 1
        p.update(3)
    assert len(records(p)) == 2
    assert events[0].snapshot.run_id != events[2].snapshot.run_id


@pytest.mark.parametrize('error, status', [(ValueError, 'failed'),
                                           (KeyboardInterrupt, 'cancelled')])
def test_compact_log_does_not_hide_failure(error, status):
    p = make(log_compact=True)
    with pytest.raises(error):
        with p:
            p.update()
            raise error('oops')
    assert len(records(p)) == 1
    assert records(p)[0].startswith(f'Progress: {status}, 1/100')


def test_compact_long_task_and_idle_label():
    clock = Clock()
    p = make(timer=clock, log_compact=True, min_interval=10, max_interval=20)
    with p:
        clock.now += 20
        p.update(0)
        assert records(p)[0].startswith('Progress: running, 0/100')
        assert 'no count change since start' in records(p)[0]
        clock.now += 20
        p.update(0)
        assert 'no count change since previous report' in records(p)[1]
        clock.now += 20
        p.update(100)
    assert records(p)[-1].startswith('Progress: completed, 100/100')


def test_compact_manager_defaults_override_and_explicit_refresh():
    stream = StringIO()
    with ProgressManager(mode='log', log_compact=True, stream=stream) as pm:
        with pm(total=1, desc='brief') as p:
            p.update()
        with pm(total=1, desc='visible', log_compact=False) as p:
            p.update()
        with pm(total=1, desc='explicit') as p:
            p.refresh()
            p.update()
    lines = stream.getvalue().splitlines()
    assert [line.split(',')[0] for line in lines] == [
        'brief: completed', 'visible: started', 'visible: completed',
        'explicit: running', 'explicit: completed']


def test_compact_does_not_change_jsonl_lifecycle():
    import json
    p = make(total=1, mode='jsonl', log_compact=True)
    with p:
        p.update()
    assert [json.loads(line)['event'] for line in records(p)] == ['start', 'terminal']
