"""Small deterministic checks for release evaluation infrastructure."""
from pathlib import Path

import pytest

DEV = Path(__file__).resolve().parents[1] / 'dev/benchmarks'


@pytest.fixture
def tools(monkeypatch):
    if not (DEV / 'bench_release.py').is_file():
        pytest.skip('developer sources not present')
    monkeypatch.syspath_prepend(str(DEV))
    import bench_release
    import agent_campaign
    return bench_release, agent_campaign


def test_benchmark_summary(tools):
    bench, _ = tools
    assert bench.distribution([4, 2, 1, 3]) == dict(min=1, max=4, median=2.5, p90=4)
    assert list(bench.source('generator', 5)) == list(range(5))
    assert bench.parse_artifact('candidate:python=.')[0:2] == ('candidate', 'python')
    with pytest.raises(ValueError):
        bench.parse_artifact('candidate:invalid=.')


def test_model_extraction(tools):
    _, agent = tools
    assert agent.extract(b'x = 1') == 'x = 1\n'
    assert agent.extract(b'Here is code:\n```python\nx = 1\n```') == 'x = 1\n'
    with pytest.raises((SyntaxError, ValueError)):
        agent.extract(b'```python\nx = 1\n```\n```python\nx = 2\n```')


def test_campaign_manifest(tools, tmp_path):
    from types import SimpleNamespace
    _, agent = tools
    directory = tmp_path / 'campaign'
    agent.prepare(SimpleNamespace(directory=directory, repeat=1, split='held-out', condition=['basic'], model='fixture-not-a-model', config='{}'))
    manifest = agent.read_manifest(directory)
    assert manifest['tasks'] and all(t['split'] == 'held-out' for t in manifest['tasks'])
    with pytest.raises(ValueError, match='executes generated code'):
        agent.score(SimpleNamespace(directory=directory, execute_trusted=False))
    path = directory / manifest['tasks'][0]['id'] / 'prompt.txt'
    path.write_text('tampered', encoding='utf-8')
    with pytest.raises(ValueError, match='Prompt changed'):
        agent.read_manifest(directory)
