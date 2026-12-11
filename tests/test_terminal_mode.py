"""M8: terminal rendering is a bounded projection of engine samples."""
from io import BytesIO, StringIO, TextIOWrapper
import os
import re
import unicodedata

import pytest

from progiter import ProgIter, ProgressManager
from progiter._terminal import cell_width, duration, safe_text, terminal_width


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in os.environ.copy():
        if key.startswith('PROGITER_') or key in {'COLUMNS', 'TERM'}:
            monkeypatch.delenv(key)


def task(**kw):
    options = dict(total=100, mode='terminal', stream=StringIO(), timer=Clock(),
                   ncols=100, clearline=False, time_thresh=0)
    options.update(kw)
    return ProgIter(**options)


def body(prog):
    return prog.format_message_parts()[1]


def test_terminal_snapshot_projection():
    clock = Clock()
    events = []
    p = task(timer=clock, desc='Index images', total=10000,
             unit='image', event_sink=events.append)
    p.begin()
    clock.now = 40
    p.update(4000)
    msg = body(p)
    assert '40%' in msg and '4,000/10,000 image' in msg
    assert '100 image/s' in msg and 'ETA 1m00s' in msg and '40s elapsed' in msg
    assert re.search(r'\[#+-+\]', msg)
    snapshot = p.snapshot()
    assert snapshot.completed == 4000 and snapshot.total == 10000
    assert snapshot.unit == 'image' and snapshot.rate == 100 and snapshot.eta == 60
    clock.now = 100
    p.update(6000)
    p.close()
    assert 'completed' in p.stream.getvalue().splitlines()[-1]
    assert 'ETA' not in body(p)
    assert events[-1].snapshot.status == 'completed'
    assert events[-1].snapshot.completed == 10000


def test_byte_scaling_and_chunks():
    clock = Clock()
    p = task(timer=clock, unit='byte', total=1024**3)
    p.begin()
    clock.now = 2
    p.update(512 * 1024**2)
    msg = body(p)
    assert '512 MiB/1 GiB' in msg and '256 MiB/s' in msg and '50%' in msg
    assert p.snapshot().completed == 512 * 1024**2
    p.total = 768 * 1024**2
    assert '512/768 MiB' in body(p)
    p.total = None
    assert '512 MiB' in body(p) and '%' not in body(p) and '[' not in body(p)
    p.close()
    p = task(timer=clock, total=10, chunksize=1024, unit='byte')
    p.begin()
    clock.now += 2
    p.update(4)
    msg = body(p)
    assert '4/10 chunks' in msg and '2 KiB/s' in msg
    assert p.snapshot().completed == 4 and p.snapshot().rate == 2
    p.close()


@pytest.mark.parametrize('width', [1, 2, 5, 8, 12, 20, 40, 60, 80, 120])
@pytest.mark.parametrize('clearline', [True, False])
def test_width_bounds(width, clearline):
    p = task(ncols=width, clearline=clearline, desc='\u4e2d\u6587 e\u0301 \U0001f600 ' * 40,
             total=1000000000, unit='\u4e2d\u6587')
    p.begin()
    p.update(123456789)
    p.set_postfix('extra \x1b[2J\r\n\u4e2d\u6587' * 40)
    p.close()
    for line in re.split('[\r\n]', p.stream.getvalue()):
        assert cell_width(line) <= width - 1
        assert '\x1b' not in line
    if not clearline:
        assert '\r' not in p.stream.getvalue()
    assert p.stream.getvalue().endswith('\n')
    if width >= 8:
        assert 'closed' in body(p)


def test_narrow_outcome_priority():
    p = task(ncols=14, desc='description which cannot fit', total=1000000000)
    p.update(123456789)
    p.close()
    assert body(p).startswith('closed')
    assert cell_width(body(p)) <= 13


def test_unicode_and_control_sanitization():
    stream = StringIO()
    assert safe_text(stream, '\u0301\u0301e\u0301 \u0301a') == 'e\u0301 a'
    p = task(desc='\u4e2d\u6587 e\u0301\x1b[2J\r\n\u202ehidden\u200d', ncols=100,
             show_times=False)
    p.begin()
    p.set_postfix('x\r\n\x1b[31m')
    msg = body(p)
    assert '\u4e2d\u6587 e\u0301' in msg
    assert all(not unicodedata.category(c).startswith('C') for c in msg)
    assert 'x [31m' in msg
    p.close()


def test_ascii_stream_and_shrinking_line():
    raw = BytesIO()
    stream = TextIOWrapper(raw, encoding='ascii')
    p = task(stream=stream, ncols=80, desc='\u4e2d\u6587', clearline=True,
             show_times=False)
    p.begin()
    p.set_postfix('long ' * 10)
    previous = p._prev_msg_len
    p.set_description('x', refresh=False)
    p.set_postfix('')
    last = raw.getvalue().decode('ascii').split('\r')[-1]
    assert cell_width(last) == previous
    assert last.rstrip() == body(p)
    assert '\\u4e2d' in raw.getvalue().decode('ascii')
    p.close()
    stream.detach()


def test_width_resolution_and_resize(monkeypatch):
    class Stream(StringIO):
        def fileno(self):
            return 42
    stream = Stream()
    columns = [90]
    calls = []
    original_get_size = os.get_terminal_size

    def get_size(fd=1):
        # os is shared with pytest, shutil, and other libraries. Only fake
        # the descriptor belonging to our test stream; preserve the real
        # function's behavior (including its default argument) otherwise.
        if fd != 42:
            return original_get_size(fd)
        calls.append(fd)
        return os.terminal_size((columns[0], 20))

    monkeypatch.setattr(os, 'get_terminal_size', get_size)
    # pytest's own terminal writer can query stdout during this test.
    # Check that the patched function delegates rather than asserting.
    try:
        stdout_size = original_get_size(1)
    except OSError:
        with pytest.raises(OSError):
            os.get_terminal_size()
    else:
        assert os.get_terminal_size() == stdout_size
    monkeypatch.setenv('COLUMNS', '120')
    p = task(stream=stream, ncols=None, clearline=True, desc='Long description' * 10)
    p.begin()
    assert terminal_width(stream, None) == 90
    assert calls and set(calls) == {42}
    count = len(calls)
    assert terminal_width(stream, 20) == 20
    assert len(calls) == count
    assert len(body(p)) > 30
    columns[0] = 30
    p.refresh()
    assert cell_width(stream.getvalue().split('\r')[-1]) <= 29
    columns[0] = 0
    assert terminal_width(stream, None) == 120
    for invalid in ['bad', '0', '-1']:
        monkeypatch.setenv('COLUMNS', invalid)
        assert terminal_width(StringIO(), None) == 80
    p.close()


@pytest.mark.skipif(os.name != 'posix', reason='POSIX PTY required')
def test_real_pty_size_and_redraw(monkeypatch):
    import fcntl
    import pty
    import select
    import struct
    import termios
    import tty
    monkeypatch.setenv('TERM', 'xterm')
    master, slave = pty.openpty()
    try:
        tty.setraw(slave)
        def read_frame():
            assert select.select([master], [], [], 5)[0], 'PTY frame timed out'
            return os.read(master, 4096).decode()
        with os.fdopen(os.dup(slave), 'w', encoding='utf-8', newline='') as stream:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 100, 0, 0))
            p = task(stream=stream, ncols=None, clearline=True, desc='Job')
            assert terminal_width(stream, None) == 100
            p.begin()
            first = read_frame()
            assert first.startswith('\r') and first.endswith('\x1b[K')
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 36, 0, 0))
            assert terminal_width(stream, None) == 36
            p.update(20)
            second = read_frame()
            assert cell_width(second[1:-3]) <= 35
            assert second.endswith('\x1b[K')
            p.close()
            final = read_frame()
            assert 'closed' in final and '\x1b[K' in final
    finally:
        os.close(slave)
        os.close(master)


@pytest.mark.parametrize('ncols', [0, -1, 2.5, True, '80'])
def test_invalid_fixed_width(ncols):
    with pytest.raises(ValueError, match='ncols'):
        task(ncols=ncols)


@pytest.mark.parametrize('seconds,expected', [(0, '0s'), (0.0001, '100us'),
    (0.25, '250ms'), (1.25, '1.2s'), (30, '30s'), (62, '1m02s'),
    (3720, '1h02m'), (90000, '1d01h'), (float('inf'), '?'), (None, '?')])
def test_durations(seconds, expected):
    assert duration(seconds) == expected


@pytest.mark.parametrize('total', [None, 0, -1])
def test_no_fake_total_or_percent(total):
    p = task(total=total)
    p.begin()
    assert '%' not in body(p) and '[' not in body(p) and 'ETA' not in body(p)
    p.close()


def test_display_flags_and_finalization():
    clock = Clock()
    p = task(timer=clock, total=10, show_percent=False, show_times=False)
    p.update(10)
    assert '10/10' in body(p) and '%' not in body(p) and 'ETA' not in body(p)
    assert 'elapsed' not in body(p) and '/s' not in body(p)
    p.close()
    assert p.stream.getvalue().splitlines()[-1] == '10/10 completed'
    # Exactly reaching an estimate does not mark a running task completed.
    p.reset(total=5)
    p.update(6)
    assert p.status == 'running'
    assert '6/5' in body(p)
    p.close()
    assert p.status == 'completed'


@pytest.mark.parametrize('exception,status', [(ValueError, 'failed'), (KeyboardInterrupt, 'cancelled')])
def test_final_outcomes(exception, status):
    p = task(total=3)
    with pytest.raises(exception):
        with p:
            p.update(1)
            raise exception('boom')
    assert status in p.stream.getvalue().splitlines()[-1]
    assert 'boom' not in p.stream.getvalue()


def test_manager_nested_and_write(monkeypatch):
    stream = StringIO()
    pm = ProgressManager(mode='terminal', stream=stream, ncols=60, show_times=False)
    outer = pm(total=2, desc='Outer')
    outer.begin()
    for i in pm(range(2), desc='Inner'):
        pm.write('message')
        outer.update()
    outer.close()
    output = stream.getvalue()
    assert 'Inner:' in output and 'Outer:' in output and '\nmessage\n' in output
    assert output.endswith('\n') and not pm.backend.prog_iters
    for line in re.split('[\r\n]', output):
        assert cell_width(line) <= 59


def test_terminal_only_options_leave_other_modes_unchanged():
    for mode in ('legacy', 'log', 'jsonl', 'silent'):
        if mode == 'jsonl':
            continue  # Unique run identity makes complete byte comparison invalid.
        p1, p2 = task(mode=mode, ncols=4), task(mode=mode, ncols=100)
        for p in (p1, p2):
            p.update(100)
            p.close()
        assert p1.stream.getvalue() == p2.stream.getvalue()
    p = ProgIter(total=5, stream=StringIO())
    assert p.mode == 'legacy'
