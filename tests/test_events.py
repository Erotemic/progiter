"""Public snapshots and structured event contract (M5)."""
from io import StringIO, BytesIO, TextIOWrapper
import json
import os
import subprocess
import sys

import pytest

from progiter import ProgIter, ProgressManager, ProgressSnapshot, ProgressEvent


class Clock:
    def __init__(self):
        self.now = 0.0
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.now


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in os.environ.copy():
        if key.startswith('PROGITER_'):
            monkeypatch.delenv(key)


def make(**kw):
    defaults = dict(stream=StringIO(), timer=Clock(), mode='jsonl', total=10,
                    min_interval=10, max_interval=60)
    defaults.update(kw)
    return ProgIter(**defaults)


def records(stream):
    raw = stream.getvalue()
    assert '\r' not in raw and '\x1b' not in raw
    assert not raw or raw.endswith('\n')
    return [json.loads(line, parse_constant=lambda x: pytest.fail(x))
            for line in raw.splitlines()]


def test_snapshot_is_immutable_freshness_and_no_render():
    clock = Clock()
    p = make(timer=clock, initial=2, unit='byte', metadata={'batch': 3})
    s0 = p.snapshot()
    assert isinstance(s0, ProgressSnapshot)
    assert s0.status == 'created' and s0.completed == 2
    assert s0.elapsed is None and s0.rate is None and s0.eta is None
    assert clock.calls == 0 and p.stream.getvalue() == ''
    with pytest.raises(AttributeError):
        s0.completed = 99
    with pytest.raises(TypeError):
        s0.metadata['batch'] = 4
    p.begin()
    clock.now = 2
    p.update(2)
    before = p.stream.getvalue()
    frequency, next_idx = p.freq, p._next_measure_idx
    count = clock.calls
    clock.now = 5
    cached = p.snapshot(fresh=False)
    assert clock.calls == count
    fresh = p.snapshot()
    assert clock.calls == count + 1
    assert cached.elapsed == 2 and fresh.elapsed == 5
    assert fresh.completed == fresh.sampled_count == 4
    assert fresh.sample_elapsed == 2 and fresh.seconds_since_progress == 3
    assert fresh.rate == 1 and fresh.eta == 6
    assert fresh.unit == 'byte' and fresh.counting == 'manual'
    assert (p.freq, p._next_measure_idx) == (frequency, next_idx)
    assert p.stream.getvalue() == before
    assert s0.task_id == fresh.task_id and s0.run_id == fresh.run_id
    p.close()
    final = p.snapshot()
    clock.now = 500
    assert p.snapshot() == final
    assert final.status == 'closed' and final.eta is None


def test_snapshot_inside_fast_iterable_reports_unsampled_count():
    p = make(iterable=range(10), adjust=False, freq=100)
    it = iter(p)
    next(it)
    snap = p.snapshot(fresh=False)
    assert snap.completed == 1 and snap.sampled_count == 0
    assert snap.counting == 'yield' and snap.seconds_since_progress is None
    assert snap.rate is None
    assert not p.finished
    it.close()
    assert p.snapshot().status == 'closed'


def test_snapshot_metadata_copied_and_extra_not_evaluated():
    data = {'group': 'A', 'value': 1.5, 'cached': True, 'other': None}
    p = make(metadata=data)
    data['group'] = 'B'
    p.set_extra(lambda: pytest.fail('snapshot/jsonl must not call dynamic extras'))
    list(p(range(1)))
    s = p.snapshot()
    assert s.metadata['group'] == 'A' and s.extra is None
    clone = s.to_dict()
    clone['metadata']['group'] = 'C'
    assert s.metadata['group'] == 'A'
    assert records(p.stream)[-1]['metadata']['group'] == 'A'


@pytest.mark.parametrize('metadata,exc', [({1: 'x'}, TypeError),
    ({'x': [1]}, TypeError), ({'x': float('inf')}, ValueError),
    ({'x': float('nan')}, ValueError)])
def test_metadata_validation(metadata, exc):
    with pytest.raises(exc):
        make(metadata=metadata)


@pytest.mark.parametrize('kw,exc', [({'task_id': ''}, ValueError),
    ({'unit': ''}, ValueError), ({'parent': 'other'}, TypeError),
    ({'event_sink': []}, TypeError)])
def test_argument_validation(kw, exc):
    with pytest.raises(exc):
        make(**kw)


def test_jsonl_and_sink_identical_and_sparse():
    events = []
    clock = Clock()
    p = make(event_sink=events.append, timer=clock, total=100,
             task_id='benchmark', time_thresh=0)
    p.begin()
    for i in range(1, 101):
        clock.now = i
        p.update()
    p.close()
    p.close()
    p.refresh()
    p.display_message()
    rows = records(p.stream)
    assert len(rows) == 12
    assert rows == [event.to_dict() for event in events]
    assert all(isinstance(event, ProgressEvent) for event in events)
    assert [json.loads(event.to_json()) for event in events] == rows
    assert rows[0]['event'] == 'start' and rows[-1]['event'] == 'terminal'
    assert rows[-1]['status'] == 'completed' and rows[-1]['completed'] == 100
    assert rows[-1]['eta'] == 0 and rows[-1]['elapsed'] == 100
    assert [row['sequence'] for row in rows] == list(range(1, 13))
    assert {row['schema_version'] for row in rows} == {1}
    assert {row['task_id'] for row in rows} == {'benchmark'}
    assert len({row['run_id'] for row in rows}) == 1


@pytest.mark.parametrize('exc,status', [(ValueError, 'failed'),
                                         (KeyboardInterrupt, 'cancelled')])
def test_outcomes_and_no_exception_message(exc, status):
    p = make(total=None)
    with pytest.raises(exc):
        with p:
            p.update(3)
            raise exc('private message')
    row = records(p.stream)[-1]
    assert row['event'] == 'terminal' and row['status'] == status
    assert row['completed'] == 3 and row['total'] is None and row['eta'] is None
    assert 'private message' not in p.stream.getvalue()


def test_unknown_total_exhaustion_and_reset_identity():
    p = make(total=None, iterable=(x for x in range(3)))
    assert list(p) == [0, 1, 2]
    final = records(p.stream)[-1]
    assert final['status'] == 'completed' and final['total'] is None
    p.reset(total=2)
    p.iterable = range(2)
    assert list(p) == [0, 1]
    rows = records(p.stream)
    assert rows[0]['task_id'] == rows[-1]['task_id']
    assert rows[0]['run_id'] != rows[-1]['run_id']
    assert rows[-2]['sequence'] == 1 and rows[-1]['sequence'] == 2


def test_close_before_start_and_disabled():
    p = make()
    p.close()
    p.close()
    rows = records(p.stream)
    assert len(rows) == 1 and rows[0]['event'] == 'terminal'
    assert rows[0]['status'] == 'closed' and rows[0]['elapsed'] is None
    events = []
    p = make(iterable=range(3), enabled=False, event_sink=events.append)
    assert list(p) == [0, 1, 2]
    p.close()
    assert p.snapshot().status == 'created' and not p.snapshot().enabled
    assert p.snapshot().completed == 0 and p.snapshot().elapsed is None
    assert not events and not records(p.stream)


def test_idle_dynamic_total_and_count_correction():
    clock = Clock()
    p = make(timer=clock, time_thresh=0)
    p.begin()
    clock.now = 10
    p.update(2)
    clock.now = 75
    p.update(0)
    rows = records(p.stream)
    assert rows[-1]['completed'] == 2 and rows[-1]['seconds_since_progress'] == 65
    assert rows[-1]['sample_elapsed'] == 10
    p.total = 20
    p.set_postfix(errors=3)
    rows = records(p.stream)
    assert rows[-1]['total'] == 20 and rows[-1]['extra'] == 'errors=3'
    clock.now = 80
    p.update(-1)
    assert p.snapshot().completed == 1 and p.snapshot().sample_elapsed == 80
    p.close()


@pytest.mark.parametrize('backend', ['progiter', 'rich', 'none'])
def test_callback_backend_parity_and_parent_run(backend):
    if backend == 'rich':
        pytest.importorskip('rich')
    kw = {'measure': True} if backend == 'none' else {}
    events = []
    with ProgressManager(backend=backend, stream=StringIO(), event_sink=events.append,
                         **kw) as pm:
        outer = pm.progiter(total=1, task_id='outer')
        child = pm.progiter(range(2), parent=outer, task_id='child')
        # Identity is assigned without starting either task.
        assert not outer.started
        outer.begin()
        assert list(child) == [0, 1]
        outer.update()
        outer.close()
        parent = outer.snapshot()
        assert child.snapshot().parent_id == parent.task_id
        assert child.snapshot().parent_run_id == parent.run_id
        outer.reset()
        assert child.snapshot().parent_run_id != outer.snapshot().run_id
    assert {e.snapshot.task_id for e in events} == {'outer', 'child'}
    assert sum(e.event == 'terminal' for e in events) == 2
    if backend == 'none':
        assert pm.backend.default_progkw['stream'].getvalue() == ''


def test_silent_manager_sink_on_identical_final_sample():
    events = []
    p = make(mode='legacy', event_sink=events.append, timer=Clock(), total=0)
    p.begin()
    p.end()
    assert [e.event for e in events] == ['start', 'terminal']


def test_sink_errors_propagate_and_terminal_is_not_retried():
    calls = []

    def sink(event):
        calls.append(event)
        if event.event == 'terminal':
            raise OSError('sink')

    p = make(event_sink=sink)
    p.update(1)
    with pytest.raises(OSError, match='sink'):
        p.close()
    p.close()
    assert sum(e.event == 'terminal' for e in calls) == 1
    assert len([r for r in records(p.stream) if r['event'] == 'terminal']) == 1

    p = make(event_sink=sink)
    with pytest.raises(ValueError, match='application'):
        with p:
            raise ValueError('application')
    assert p.status == 'failed'


def test_jsonl_flush_error_not_swallowed():
    class Broken(StringIO):
        def flush(self):
            raise OSError('flush')

    p = make(stream=Broken())
    with pytest.raises(OSError, match='flush'):
        p.begin()
    assert p.status == 'failed'


def test_jsonl_info_and_environment(monkeypatch):
    monkeypatch.setenv('PROGITER_MODE', 'jsonl')
    stream = StringIO()
    with ProgressManager(stream=stream) as pm:
        assert pm.backend_key == 'progiter'
        pm.update_info('before\nwork')
        with pm.progiter(total=1) as p:
            pm.update_info('during\x1b')
            p.update()
        pm.update_info('after')
    rows = records(stream)
    assert [r['event'] for r in rows if r['event'] == 'info'] == ['info'] * 3
    assert rows[0]['message'] == 'before\nwork'
    assert rows[2]['message'] == 'during\x1b'
    assert rows[2]['task_id'] == rows[1]['task_id']
    monkeypatch.setenv('PROGITER_DISABLE', '1')
    p = ProgIter(range(1), stream=stream)
    assert list(p) == [0] and p.disable
    assert records(stream) == rows


def test_unicode_ascii_stream_and_nonfinite_estimates():
    buffer = BytesIO()
    stream = TextIOWrapper(buffer, encoding='ascii')
    p = make(stream=stream, desc='A\n\r\x1b☃', metadata={'☃': '雪'})
    p.begin()
    p._iters_per_second = float('inf')
    p.refresh()
    p.close()
    rows = [json.loads(line) for line in buffer.getvalue().splitlines()]
    assert rows[0]['desc'] == 'A\n\r\x1b☃'
    assert rows[0]['metadata'] == {'☃': '雪'}
    assert rows[1]['rate'] is None and rows[1]['eta'] is None


def test_subprocess_jsonl_pipe():
    result = subprocess.run([sys.executable, '-c',
        "from progiter import ProgIter; list(ProgIter(range(3), desc='test'))"],
        env={**os.environ, 'PROGITER_MODE': 'jsonl'}, capture_output=True,
        text=True, check=True, timeout=10)
    rows = records(StringIO(result.stdout))
    assert [r['event'] for r in rows] == ['start', 'terminal']
    assert rows[-1]['completed'] == 3 and not result.stderr


def test_jsonl_preview_does_not_deliver_event():
    p = make()
    data = json.loads(p.format_message())
    assert data['status'] == 'created' and 'event' not in data
    assert p.stream.getvalue() == ''
    p.begin()
    assert records(p.stream)[0]['sequence'] == 1
    p.close()
