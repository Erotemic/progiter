"""M6: clock observations, statistical samples, and rendering are distinct."""
from io import StringIO

import pytest

from progiter import ProgIter, ProgressManager


class Clock:
    def __init__(self):
        self.now = 0.0
        self.calls = []

    def __call__(self):
        self.calls.append(self.now)
        return self.now


def make(clock, **kw):
    kw.setdefault('mode', 'legacy')  # Observe scheduler emissions without sparse throttling.
    return ProgIter(timer=clock, stream=StringIO(), **kw)


@pytest.mark.parametrize('cap', [1, 4, 8, 16, 32, 64])
def test_auto_bounded_probes_and_recovery(cap):
    clock = Clock()
    events = []
    p = make(clock, iterable=range(10000), max_probe_items=cap,
             event_sink=events.append, time_thresh=2)
    it = iter(p)
    # Reach the maximum gap, then change work immediately after a probe.
    for _ in range(4 * cap + 10):
        clock.now += 1e-6
        next(it)
    assert p.freq == cap
    while p.n != p._next_measure_idx:
        clock.now += 1e-6
        next(it)
    clock.now += 1e-6
    next(it)  # a probe just occurred before this yield
    before = len(events)
    for _ in range(cap):
        clock.now += 3
        next(it)
    assert len(events) > before
    assert p.freq == 1
    before = len(events)
    for _ in range(3):
        clock.now += 3
        next(it)
    assert len(events) == before + 3
    # Fast work returns: gap grows again, with no permanent classification.
    for _ in range(4 * cap + 10):
        clock.now += 1e-6
        next(it)
    assert p.freq == cap
    it.close()


def test_auto_fast_clock_checks_are_not_rate_samples():
    clock = Clock()
    p = make(clock, iterable=range(4096), max_probe_items=16)
    for _ in p:
        clock.now += 1e-6
    assert 250 <= len(clock.calls) <= 270
    # Initial and terminal rates, not one measurement per clock check.
    assert len(p._measurements) <= 3
    assert p.n == 4096 and p.status == 'completed'


def test_auto_initial_large_freq_zero_threshold_and_reset():
    clock = Clock()
    p = make(clock, iterable=range(80), freq=10000, max_probe_items=8)
    it = iter(p)
    next(it)
    assert p.freq == 8
    it.close()
    p.reset()
    assert p.freq == 10000
    p.time_thresh = 0
    for _ in p:
        clock.now += 1
    assert p.freq == 1 and p.n == 80
    assert p._iters_per_second == 1


@pytest.mark.parametrize('options', [dict(adjust=False, freq=100),
                                     dict(homogeneous=True, freq=100)])
def test_explicit_fast_modes_are_not_capped(options):
    clock = Clock()
    p = make(clock, iterable=range(10000), max_probe_items=1, **options)
    it = iter(p)
    for _ in range(20):
        clock.now += 1
        next(it)
    assert len(clock.calls) == 1
    it.close()


def test_explicit_per_item_mode():
    clock = Clock()
    p = make(clock, iterable=range(50), homogeneous=False)
    for _ in p:
        clock.now += 1
    assert len(clock.calls) >= 51


@pytest.mark.parametrize('cap', [0, -1, 1.5, True, '16'])
def test_invalid_probe_cap(cap):
    with pytest.raises(ValueError, match='max_probe_items'):
        ProgIter(max_probe_items=cap)


def test_manual_updates_and_backwards_count_correction_dont_hide_probe():
    clock = Clock()
    p = make(clock, iterable=range(1000), max_probe_items=8, initial=50)
    it = iter(p)
    for _ in range(50):
        next(it)
        clock.now += 1e-6
    p.update(10)
    p.n -= 100
    before = len(clock.calls)
    # Eight newly yielded items must be resumed before their timing is known.
    for _ in range(9):
        clock.now += 1
        next(it)
    assert len(clock.calls) > before
    assert p.n == 19
    it.close()


@pytest.mark.parametrize('mode', ['legacy', 'log', 'jsonl'])
def test_cooperative_idle_does_not_replace_rate_sample(mode):
    clock = Clock()
    p = make(clock, total=10, mode=mode, min_interval=0, max_interval=2)
    p.begin()
    clock.now = 1
    p.update()
    sample = p.snapshot(fresh=False)
    clock.now = 20
    p.update(0)
    idle = p.snapshot(fresh=False)
    assert idle.elapsed == 20 and idle.sample_elapsed == sample.sample_elapsed == 1
    assert idle.rate == sample.rate == 1
    assert idle.seconds_since_progress == 19
    before = p.stream.getvalue()
    clock.now = 20.1
    p.update(0)
    assert p.stream.getvalue() == before
    p.close()


def test_eta_window_one_is_last_interval():
    clock = Clock()
    p = make(clock, total=10, eta_window=1)
    p.begin()
    clock.now = 2
    p.update(2)
    clock.now = 3
    p.update(2)
    snap = p.snapshot()
    assert snap.rate == 2 and snap.eta == 3
    p.close()


@pytest.mark.parametrize('backend', ['progiter', 'none', 'rich'])
def test_manager_probe_cap_forwarding(backend):
    if backend == 'rich':
        pytest.importorskip('rich')
    clock = Clock()
    options = {'measure': True} if backend == 'none' else {}
    with ProgressManager(backend=backend, stream=StringIO(), **options) as pm:
        p = pm(range(100), timer=clock, max_probe_items=4)
        for _ in p:
            clock.now += 1e-6
        assert p.freq == 4 and p.n == 100


def test_probe_cap_environment_precedence(monkeypatch):
    monkeypatch.setenv('PROGITER_MAX_PROBE_ITEMS', '4')
    assert ProgIter().max_probe_items == 4
    assert ProgIter(max_probe_items=8).max_probe_items == 8
    with ProgressManager(backend='progiter', max_probe_items=3, stream=StringIO()) as pm:
        assert pm(range(1)).max_probe_items == 3
        assert pm(range(1), max_probe_items=2).max_probe_items == 2
    monkeypatch.setenv('PROGITER_MAX_PROBE_ITEMS', 'bad')
    with pytest.raises(ValueError, match='PROGITER_MAX_PROBE_ITEMS'):
        ProgIter()
    assert ProgIter(max_probe_items=1).max_probe_items == 1
