"""Contracts for opt-in owner-drained updates and borrowed stream adapters."""
from concurrent.futures import ThreadPoolExecutor
from io import BufferedReader, BytesIO, StringIO
import os
import threading

import pytest

from progiter import ProgIter, ProgressManager, ProgressUpdates, ProgressStream


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith('PROGITER_'):
            monkeypatch.delenv(name)


@pytest.mark.parametrize('backend', ['standalone', 'progiter', 'none', 'rich'])
def test_concurrent_producers_backend_parity(backend):
    from contextlib import ExitStack
    owner = threading.current_thread()
    observed = []

    def sink(event):
        assert threading.current_thread() is owner
        observed.append(event)

    with ExitStack() as stack:
        kw = dict(total=4000, stream=StringIO(), event_sink=sink)
        if backend == 'standalone':
            prog = stack.enter_context(ProgIter(**kw))
        else:
            if backend == 'rich':
                pytest.importorskip('rich')
            settings = {'measure': True} if backend == 'none' else {}
            pm = stack.enter_context(ProgressManager(backend=backend, **settings))
            prog = stack.enter_context(pm(**kw))
        with prog.collect_updates() as updates:
            assert isinstance(updates, ProgressUpdates)
            gate = threading.Barrier(5)

            def worker():
                gate.wait(timeout=5)
                for _ in range(1000):
                    updates.update()

            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(worker) for _ in range(4)]
                gate.wait(timeout=5)
                drained = updates.drain()
                for f in futures:
                    f.result(timeout=5)
            drained += updates.drain()
            assert drained == 4000
            assert prog.n == 4000
            assert updates.drain() == 0
    assert prog.status == 'completed'
    assert observed[0].event == 'start'
    assert observed[-1].snapshot.completed == 4000
    assert observed[-1].snapshot.status == 'completed'
    with pytest.raises(RuntimeError, match='closed'):
        updates.update()


def test_update_during_delivery_is_retained():
    # A sink can wait for an independent producer. The lock must not be held
    # across delivery, and that producer's update belongs to the next batch.
    with ThreadPoolExecutor(max_workers=1) as pool:
        injected = False
        updates = None

        def sink(event):
            nonlocal injected
            if event.snapshot.completed == 3 and not injected:
                injected = True
                pool.submit(updates.update, 4).result(timeout=3)

        with ProgIter(total=7, stream=StringIO(), time_thresh=0, mode='legacy',
                      event_sink=sink) as prog:
            with prog.collect_updates() as updates:
                updates.update(3)
                assert updates.drain() == 3
                assert injected
                assert prog.n == 3
                assert updates.drain() == 4
        assert prog.n == 7


def test_owner_only_drain_and_close():
    with ProgIter(total=2, stream=StringIO()) as p, ThreadPoolExecutor(max_workers=1) as pool:
        with p.collect_updates() as updates:
            pool.submit(updates.update, 2).result(timeout=3)
            for method in [updates.drain, updates.close, updates.__enter__]:
                with pytest.raises(RuntimeError, match='owner thread'):
                    pool.submit(method).result(timeout=3)
            assert p.n == 0
        assert p.n == 2
        updates.close()  # Idempotent on owner.
        with pytest.raises(RuntimeError, match='closed'):
            updates.drain()
    assert p.status == 'completed'


@pytest.mark.parametrize('value', [-1, 1.5, True, None, '1'])
def test_invalid_producer_increment(value):
    with ProgIter(total=0, stream=StringIO()) as prog, prog.collect_updates() as updates:
        with pytest.raises(ValueError, match='nonnegative integer'):
            updates.update(value)
    assert prog.n == 0


def test_counter_context_drains_on_exception():
    p = ProgIter(total=10, stream=StringIO())
    with pytest.raises(LookupError, match='original'):
        with p, p.collect_updates() as updates:
            updates.update(3)
            raise LookupError('original')
    assert p.n == 3 and p.status == 'failed'
    with pytest.raises(RuntimeError, match='closed'):
        updates.update()


def test_counter_delivery_failure_seals_and_does_not_retry():
    def sink(event):
        if event.snapshot.completed == 2:
            raise OSError('sink failed')

    p = ProgIter(total=2, stream=StringIO(), time_thresh=0, mode='legacy', event_sink=sink)
    with pytest.raises(OSError, match='sink failed'):
        with p, p.collect_updates() as updates:
            updates.update(2)
            updates.drain()
    assert p.n == 2 and p.status == 'failed'
    with pytest.raises(RuntimeError, match='closed'):
        updates.update()
    updates.close()
    assert p.n == 2


def test_counter_cleanup_preserves_application_error():
    def sink(event):
        if event.snapshot.completed == 2:
            raise OSError('sink failed')

    p = ProgIter(total=2, stream=StringIO(), time_thresh=0, mode='legacy', event_sink=sink)
    with pytest.raises(ValueError, match='application error'):
        with p, p.collect_updates() as updates:
            updates.update(2)
            raise ValueError('application error')
    assert p.n == 2 and p.status == 'failed'


def test_closed_counter_rejects_late_producer_even_during_delivery():
    with ThreadPoolExecutor(max_workers=1) as pool:
        def sink(event):
            if event.snapshot.completed == 1:
                with pytest.raises(RuntimeError, match='closed'):
                    pool.submit(updates.update).result(timeout=3)

        with ProgIter(total=1, stream=StringIO(), time_thresh=0, mode='legacy', event_sink=sink) as p:
            with p.collect_updates() as updates:
                updates.update()
        assert p.n == 1 and p.status == 'completed'


def test_adapters_reject_iterable_and_finished_tasks():
    p = ProgIter([1, 2], stream=StringIO())
    with pytest.raises(ValueError, match='without an iterable'):
        p.collect_updates()
    with pytest.raises(ValueError, match='without an iterable'):
        p.wrap_stream(BytesIO())
    p = ProgIter(total=0, stream=StringIO())
    with p:
        pass
    with pytest.raises(RuntimeError, match='finished'):
        p.collect_updates()
    with pytest.raises(RuntimeError, match='finished'):
        p.wrap_stream(BytesIO())


def test_stale_adapters_cannot_update_new_run_or_perform_io():
    raw = BytesIO(b'abc')
    p = ProgIter(total=3, stream=StringIO())
    updates = p.collect_updates()
    wrapped = p.wrap_stream(raw)
    updates.update(2)
    p.reset()
    with pytest.raises(RuntimeError, match='reset run'):
        updates.drain()
    with pytest.raises(RuntimeError, match='reset run'):
        wrapped.read(1)
    with pytest.raises(RuntimeError, match='closed'):
        updates.update()
    assert p.n == 0 and raw.tell() == 0 and p.status == 'created'


def test_disabled_adapters_preserve_io_and_ignore_counts():
    p = ProgIter(total=3, enabled=False, stream=StringIO())
    with p, p.collect_updates() as updates:
        updates.update(10)
        assert updates.drain() == 0
        assert p.wrap_stream(BytesIO(b'abc')).read() == b'abc'
    assert p.n == 0 and p.status == 'created'
    assert p.stream.getvalue() == ''


def test_binary_stream_counting_and_ownership(tmp_path):
    path = tmp_path / 'source.bin'
    data = b'a\nbc\nxyz'
    path.write_bytes(data)
    events = []
    with path.open('rb') as raw:
        with ProgIter(total=len(data), unit='byte', stream=StringIO(), event_sink=events.append) as p:
            wrapped = p.wrap_stream(raw)
            assert isinstance(wrapped, ProgressStream)
            assert wrapped.raw is raw
            assert wrapped.read(2) == b'a\n'
            buf = bytearray(2)
            assert wrapped.readinto(buf) == 2 and bytes(buf) == b'bc'
            assert wrapped.readline() == b'\n'
            assert list(wrapped) == [b'xyz']
            assert wrapped.read() == b''
        assert not raw.closed
        assert p.n == len(data) and p.status == 'completed'
        with pytest.raises(RuntimeError, match='finished'):
            wrapped.read()
    assert raw.closed
    assert events[-1].snapshot.unit == 'byte'
    assert events[-1].snapshot.counting == 'manual'


def test_text_stream_counts_characters_not_utf8_bytes():
    raw = StringIO('caf\u00e9\n\u2603')
    with ProgIter(total=6, unit='char', stream=StringIO()) as p:
        wrapped = p.wrap_stream(raw)
        assert wrapped.readlines() == ['caf\u00e9\n', '\u2603']
        assert p.n == 6
    assert p.status == 'completed'


def test_buffered_read_methods():
    with BufferedReader(BytesIO(b'abcdef')) as raw:
        with ProgIter(total=6, stream=StringIO()) as p:
            wrapped = p.wrap_stream(raw)
            assert wrapped.read1(2) == b'ab'
            buf = bytearray(10)
            assert wrapped.readinto1(buf) == 4
            assert bytes(buf[:4]) == b'cdef'
    assert p.n == 6 and p.status == 'completed'


def test_partial_and_nonblocking_write_and_read():
    class Partial:
        def write(self, data):
            return min(2, len(data)) if data else None

        def read(self, n=-1):
            return None

        def readinto(self, buf):
            return None

    with ProgIter(total=2, stream=StringIO()) as p:
        wrapped = p.wrap_stream(Partial())
        assert wrapped.write(b'abcdef') == 2
        assert wrapped.write(b'') is None
        assert wrapped.read() is None
        assert wrapped.readinto(bytearray(3)) is None
    assert p.n == 2 and p.status == 'completed'


def test_failed_io_is_not_counted():
    class Broken(BytesIO):
        def write(self, data):
            raise OSError('disk full')

    p = ProgIter(total=3, stream=StringIO())
    with pytest.raises(OSError, match='disk full'):
        with p:
            p.wrap_stream(Broken()).write(b'abc')
    assert p.status == 'failed' and p.n == 0


def test_real_file_write_and_seek_reread(tmp_path):
    path = tmp_path / 'out.bin'
    with path.open('w+b') as raw:
        with ProgIter(total=6, stream=StringIO()) as p:
            wrapped = p.wrap_stream(raw)
            assert wrapped.write(b'abc') == 3
            raw.seek(0)  # Unmetered operation; counts are transfers, not position.
            assert wrapped.read() == b'abc'
        assert p.n == 6 and p.status == 'completed'
    assert path.read_bytes() == b'abc'


def test_stream_owner_and_lazy_start():
    p = ProgIter(total=3, stream=StringIO())
    raw = BytesIO(b'abc')
    wrapped = p.wrap_stream(raw)
    assert p.status == 'created'
    with ThreadPoolExecutor(max_workers=1) as pool:
        with pytest.raises(RuntimeError, match='owner thread'):
            pool.submit(wrapped.read).result(timeout=3)
    assert raw.tell() == 0
    assert wrapped.read() == b'abc'
    assert p.status == 'running'
    p.close()
    assert p.status == 'completed'
