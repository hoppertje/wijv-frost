"""Feed simulated HA events through the real collector rules into a database (spec §8.1).

Runs the collector on a simulated clock: before each event, every timer that falls due
(heartbeat, pending value) fires at its exact second, as the 1-second tick would.
Samples go through the writer's row conversion and `db.commit_samples`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from tools.generator.profiles import SensorProfile
from tools.generator.simulate import Event
from wijv_frost import db
from wijv_frost.collector import Collector, Sample
from wijv_frost.config_models import MeetpuntenFile, new_meetpunt
from wijv_frost.writer import to_row

BATCH = 50_000


def meetpunten_for(profiles: Sequence[SensorProfile], start: int) -> MeetpuntenFile:
    """One meetpunt per simulated sensor, with the defaults of its unit, linked from `start`."""
    taken: set[str] = set()
    result = []
    for p in profiles:
        m = new_meetpunt(
            p.friendly_name, p.entity_id, p.unit, datetime.fromtimestamp(start, UTC), taken
        )
        m = m.model_copy(update={"key": p.entity_id.removeprefix("sensor.")})
        taken.add(m.key)
        result.append(m)
    return MeetpuntenFile(meetpunten=result)


@dataclass
class Stats:
    events: int = 0
    samples: int = 0
    end_markers: int = 0
    ignored: dict[str, int] = field(default_factory=dict)


def write_samples(
    profiles: Sequence[SensorProfile],
    events: Iterable[Event],
    start: int,
    end: int,
    db_path: Path,
    meetpunten: MeetpuntenFile | None = None,
) -> Stats:
    """Run the events through the collector and commit the samples to `db_path`.

    `meetpunten` defaults to `meetpunten_for(profiles, start)`; its keys must cover the
    profiles' entities.
    """
    conn = db.connect(db_path)
    try:
        db.migrate(conn)
        stats = Stats()
        buffer: list[Sample] = []

        def flush() -> None:
            decimals = {s.key: s.decimals for s in buffer}
            db.commit_samples(conn, [to_row(s) for s in buffer], decimals)
            stats.samples += len(buffer)
            stats.end_markers += sum(1 for s in buffer if s.value is None)
            buffer.clear()

        collector = Collector(buffer.append)
        collector.apply_config(meetpunten or meetpunten_for(profiles, start), start)
        collector.on_connect([], start)

        def advance(until: int) -> None:
            while (due := collector.next_deadline()) is not None and due <= until:
                collector.tick(due)

        for event in events:
            advance(event.ts)
            collector.on_state(
                event.entity_id, {"entity_id": event.entity_id, "state": event.state}, event.ts
            )
            stats.events += 1
            if len(buffer) >= BATCH:
                flush()
        advance(end - 1)
        collector.stop(end)
        flush()
        stats.ignored = dict(collector.ignored)
        return stats
    finally:
        conn.close()
