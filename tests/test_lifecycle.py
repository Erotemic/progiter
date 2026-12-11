"""Behavioral contract for the plain measuring engine (roadmap M0/M1)."""
from io import StringIO

import pytest

from progiter import ProgIter, ProgressManager


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make(**kw):
    defaults = dict(stream=StringIO(), timer=Clock(), clearline=False, mode='legacy')
    defaults.update(kw)
    return ProgIter(**defaults)


def test_manual_lazy_start_and_idempotent_begin():
    p = make(total=3)
    p.update()
    p.begin()
    assert p.n == 1
    p.update(2)
    p.end()
    assert p.status == 'completed'
    assert p.n == 3
    output = p.stream.getvalue()
    p.close()
    p.refresh()
    assert p.stream.getvalue() == output


def test_close_unstarted():
    p = make(total=10)
    p.close()
    p.close()
    assert p.finished and not p.started
    assert p.status == 'closed'
    assert p.stream.getvalue() == ''


@pytest.mark.parametrize('adjust,homogeneous', [(False, True), (True, True),
                                                 (True, False), (True, 'auto')])
def test_partial_iterator_close(adjust, homogeneous):
    p = make(iterable=range(10), adjust=adjust, homogeneous=homogeneous)
    it = iter(p)
    assert next(it) == 0
    assert p.n == 1  # Count yielded items, not confirmed processing.
    it.close()
    assert p.finished and p.status == 'closed'
    assert p.n == 1
    assert p.stream.getvalue().endswith('\n')
    assert '[closed]' in p.stream.getvalue()
    assert p._est_seconds_left is None


def test_context_failure_preserves_original_exception():
    p = make(iterable=range(4), clearline=True)
    it = iter(p)
    with pytest.raises(ValueError, match='application'):
        with p:
            next(it)
            raise ValueError('application')
    assert p.status == 'failed'
    assert p.n == 1
    assert p.stream.getvalue().endswith('\n')
    assert '[failed]' in p.stream.getvalue()
    assert list(it) == []  # Closing a task stops its retained iterator.


def test_context_keyboard_interrupt():
    p = make(total=3)
    with pytest.raises(KeyboardInterrupt):
        with p:
            p.update()
            raise KeyboardInterrupt()
    assert p.status == 'cancelled'
    assert '[cancelled]' in p.stream.getvalue()


@pytest.mark.parametrize('has_note_method', [True, False])
def test_context_cleanup_error_does_not_mask_application_error(has_note_method):
    class BrokenStream(StringIO):
        broken = False

        def write(self, text):
            if self.broken:
                raise OSError('renderer')
            return super().write(text)

    p = make(total=3, stream=BrokenStream())
    error = ValueError('application')
    if not has_note_method:
        error.add_note = None
    with pytest.raises(ValueError, match='application') as caught:
        with p:
            p.update()
            p.stream.broken = True
            raise error
    assert caught.value is error
    assert p.finished and p.status == 'failed'


def test_source_failure():
    def source():
        yield 0
        raise LookupError('source')

    p = make(iterable=source())
    with pytest.raises(LookupError, match='source'):
        list(p)
    assert p.status == 'failed'
    assert p.n == 1


def test_reset_restores_run_state():
    p = make(total=4, initial=1)
    p.update(3)
    p.end()
    p.freq = 99
    p.reset()
    assert not p.started and not p.finished
    assert p.status == 'created'
    assert p.total == 4 and p.n == 1 and p.freq == 1
    p.update(3)
    p.close()
    assert p.status == 'completed'
    p.reset(total=10)
    assert p.total == 10


def test_dynamic_total_and_nonnegative_eta():
    clock = Clock()
    p = make(total=5, timer=clock)
    p.begin()
    clock.now = 3
    p.update(3)
    p.total = 10
    p.refresh()
    assert '30.00%  3/10' in p.stream.getvalue()
    assert p._est_seconds_left == 7
    p.total = None
    p.refresh()
    assert p._est_seconds_left is None
    p.total = 2
    p.refresh()
    assert p._est_seconds_left == 0


def test_disabled_is_pass_through():
    clock = Clock()
    p = make(iterable=range(3), enabled=False, verbose=1, timer=clock)
    assert list(p) == [0, 1, 2]
    p.update()
    p.refresh()
    p.close()
    assert not p.started and p.n == 0
    assert p.stream.getvalue() == ''


def test_miniters_none():
    p = make(iterable=range(3), miniters=None)
    assert list(p) == [0, 1, 2]
    assert p.adjust


def test_premature_manual_end():
    p = make(total=5)
    p.update(2)
    p.end()
    assert p.status == 'closed'
    assert p._est_seconds_left is None
    assert '[closed]' in p.stream.getvalue()


def test_nested_plain_format_cache():
    stream = StringIO()
    pm = ProgressManager(backend='progiter')
    outer = pm.progiter(total=3, stream=stream)
    outer.begin()
    inner = pm.progiter(total=1, stream=stream)
    assert not outer.clearline
    before, _, after = outer.format_message_parts()
    assert before == '' and after == '\n'
    inner.close()
    outer.close()


def test_auto_sampling_recovers_after_speed_change():
    clock = Clock()
    p = make(iterable=range(100000), timer=clock, time_thresh=2)
    it = iter(p)
    for _ in range(30):
        next(it)
        clock.now += 0.000001
    before = p.stream.getvalue()
    for _ in range(20):
        clock.now += 1
        next(it)
    after = p.stream.getvalue()
    it.close()
    assert after != before


@pytest.mark.parametrize('total, count, status', [
    (None, 0, 'completed'), (0, 0, 'completed'), (2, 1, 'closed'),
    (2, 2, 'completed'), (2, 3, 'completed'), (-1, 2, 'completed'),
])
def test_manual_end_contract(total, count, status):
    p = make(total=total)
    with p:
        p.update(count)
        assert p.status == 'running'
    assert p.status == status
    assert p.n == count


@pytest.mark.parametrize('total, count', [(0, 0), (5, 2), (2, 5), (None, 2)])
def test_exhaustion_not_total_determines_completion(total, count):
    p = make(iterable=(x for x in range(count)), total=total)
    assert list(p) == list(range(count))
    assert p.n == count and p.status == 'completed'
    if total is None or count < total:
        assert p._est_seconds_left is None
    else:
        assert p._est_seconds_left == 0


def test_manual_steps_add_to_iterable_count():
    p = make(iterable=range(3), initial=4, total=13)
    for _ in p:
        p.update(2)
    assert p.n == 13


def test_no_simultaneous_consumption_or_reset():
    p = make(iterable=range(3))
    it = iter(p)
    assert next(it) == 0
    with pytest.raises(RuntimeError, match='active iterator'):
        next(iter(p))
    with pytest.raises(RuntimeError, match='active iterator'):
        p.reset()
    assert p.status == 'running'
    assert list(it) == [1, 2]
    with pytest.raises(RuntimeError, match='reset'):
        next(iter(p))
    p.reset()
    assert list(p) == [0, 1, 2]


def test_close_after_last_yield_without_observed_exhaustion():
    p = make(iterable=[1])
    it = iter(p)
    assert next(it) == 1
    p.close()
    assert p.status == 'closed'
    assert p.n == p.total == 1
    assert list(it) == []


def test_final_duration_and_total_after_last_display():
    clock = Clock()
    p = make(total=3, timer=clock)
    p.begin()
    clock.now = 3
    p.update(3)
    clock.now = 8
    p.total = 5
    p.end()
    assert p._total_seconds == 8
    assert p.status == 'closed'
    assert '3/5' in p.stream.getvalue().splitlines()[-1]
    assert '0:00:08' in p.stream.getvalue().splitlines()[-1]


def test_exhaustion_clears_eta_if_last_display_was_incomplete():
    clock = Clock()
    p = make(iterable=range(2), total=5, timer=clock,
             time_thresh=0, homogeneous=False)
    for _ in p:
        clock.now += 1
    assert p._est_seconds_left is None
    assert 'eta=?' in p.stream.getvalue().splitlines()[-1]


def test_managed_partial_close_deregisters():
    pm = ProgressManager(backend='progiter')
    p = pm.progiter(range(3), stream=StringIO())
    it = iter(p)
    next(it)
    it.close()
    assert p.status == 'closed'
    assert p not in pm.backend.prog_iters


def test_legacy_end_override_called_on_success():
    class Custom(ProgIter):
        ended = False

        def end(self):
            super().end()
            self.ended = True

    p = Custom(range(3), stream=StringIO())
    assert list(p) == [0, 1, 2]
    assert p.ended and p.status == 'completed'
