"""Release audit regressions: valid huge iterables and mapping semantics."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import pytest
from progiter import ProgIter, ProgressManager
from progiter.concurrent import ProgressMapper


@pytest.mark.parametrize('managed', [False, True])
def test_length_overflow_is_not_iteration_failure(managed):
    factory = ProgressManager(mode='silent') if managed else ProgIter
    source = range(2**100)
    with pytest.raises(OverflowError):
        len(source)
    p = factory(source, mode='silent')
    with closing(iter(p)) as it:
        assert next(it) == 0
        assert next(it) == 1
        assert p.total is None
    assert p.status == 'closed' and p.n == 2


def test_hint_overflow_is_not_iteration_failure():
    class Source:
        def __iter__(self):
            yield 0
            yield 1
        def __length_hint__(self):
            raise OverflowError('length hint exceeds platform limit')
    p = ProgIter(Source(), mode='silent')
    with closing(iter(p)) as it:
        assert next(it) == 0
        assert p.total is None
    assert p.n == 1 and p.status == 'closed'


def test_mapper_length_overflow():
    events = []
    mapper = ProgressMapper(max_workers=1, max_pending=1, mode='silent',
                            event_sink=events.append)
    with closing(mapper.map(abs, range(2**100))) as results:
        assert next(results) == 0
        assert next(results) == 1
    assert events[-1].snapshot.total is None
    assert events[-1].snapshot.status == 'closed'


def test_ordered_mapper_submission_failure_delivered_in_order():
    class RejectSecond(ThreadPoolExecutor):
        submissions = 0
        def submit(self, *args, **kwargs):
            self.submissions += 1
            if self.submissions == 2:
                raise RuntimeError('second submission rejected')
            return super().submit(*args, **kwargs)
    events = []
    with RejectSecond(max_workers=1) as pool:
        mapper = ProgressMapper(executor=pool, mode='silent',
                                max_pending=3, event_sink=events.append)
        with closing(mapper.map(abs, [-1, -2, -3])) as results:
            assert next(results) == 1
            with pytest.raises(RuntimeError, match='second submission rejected'):
                next(results)
        assert pool.submissions == 2
        assert pool.submit(abs, -5).result(timeout=5) == 5
    assert events[-1].snapshot.status == 'failed'
    assert events[-1].snapshot.completed == 1


def test_big_integer_length_hint_preserved():
    p = ProgIter(iter(range(2**100)), mode='silent')
    with closing(iter(p)) as it:
        assert next(it) == 0
        assert p.total == 2**100
    assert p.status == 'closed'
