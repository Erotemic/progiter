"""Public, versioned progress observations and events (no renderer imports)."""
from __future__ import annotations

import math
from types import MappingProxyType
from typing import Any, Literal, Mapping, NamedTuple

ProgressStatus = Literal['created', 'running', 'completed', 'closed', 'cancelled', 'failed']
EventKind = Literal['start', 'progress', 'terminal']
MetadataValue = str | int | float | bool | None
SCHEMA_VERSION = 1


def finite(value: float | None) -> float | None:
    """Convert unavailable/nonfinite timing estimates to JSON null."""
    return value if value is not None and math.isfinite(value) else None


_EMPTY_METADATA: Mapping[str, MetadataValue] = MappingProxyType({})


def freeze_metadata(metadata: Mapping[str, MetadataValue] | None) -> Mapping[str, MetadataValue]:
    if metadata is None:
        return _EMPTY_METADATA
    result = dict(metadata)
    for key, value in result.items():
        if not isinstance(key, str):
            raise TypeError('metadata keys must be strings')
        if value is not None and not isinstance(value, (str, int, float, bool)):
            raise TypeError('metadata values must be JSON scalars (not containers)')
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError('metadata floats must be finite')
    return MappingProxyType(result)


class ProgressSnapshot(NamedTuple):
    """Immutable observation, with count and timing freshness distinguished.

    ``completed`` is the current count (including initial), not a claim that
    yielded work succeeded. ``sampled_count`` and ``sample_elapsed`` identify
    the last count-changing sample, or the start sample. ``elapsed`` is the
    observation time relative to run start, in seconds. ``rate`` is the last
    available positive engine rate, not a measurement of current activity.
    ``seconds_since_progress`` measures time since that sample only when the
    current count agrees with it; it is not proof that work is stalled.
    Created or disabled runs have no timing samples. Unknown estimates are None.
    """

    task_id: str
    run_id: str
    parent_id: str | None
    parent_run_id: str | None
    desc: str
    status: ProgressStatus
    enabled: bool
    counting: Literal['yield', 'manual']
    unit: str
    completed: int
    total: int | None
    initial: int
    elapsed: float | None
    sampled_count: int | None
    sample_elapsed: float | None
    rate: float | None
    eta: float | None
    seconds_since_progress: float | None
    extra: str | None
    metadata: Mapping[str, MetadataValue]

    def to_dict(self) -> dict[str, Any]:
        """Return a detached JSON-compatible dictionary."""
        result = dict(self._asdict())
        result['metadata'] = dict(self.metadata)
        # The legacy API permits direct count/total mutation. Do not emit
        # nonstandard JSON even if a caller supplies a nonfinite float.
        for key, value in result.items():
            if isinstance(value, float) and not math.isfinite(value):
                result[key] = None
        return result


class ProgressEvent(NamedTuple):
    """Version 1 lifecycle event. Sequence numbers are per run, starting at 1."""

    event: EventKind
    sequence: int
    snapshot: ProgressSnapshot
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        """Flatten the snapshot into the wire record."""
        return dict(schema_version=self.schema_version, event=self.event,
                    sequence=self.sequence, **self.snapshot.to_dict())

    def to_json(self) -> str:
        """Serialize one strict JSON object, without a trailing newline."""
        return json_record(self.to_dict())


def json_record(record: Mapping[str, Any]) -> str:
    # Lazy import; ordinary iteration and snapshot access do not need JSON.
    import json
    return json.dumps(record, ensure_ascii=True, allow_nan=False, separators=(',', ':'))


def write_json_record(stream: Any, record: Mapping[str, Any]) -> None:
    # Single write per record. Flush failures are observable, not suppressed.
    stream.write(json_record(record) + '\n')
    stream.flush()
