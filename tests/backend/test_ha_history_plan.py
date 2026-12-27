"""Planning logic of the HA history import (spec §3.8)."""

from __future__ import annotations

import itertools

from wijv_frost.ha_history_plan import (
    EntityData,
    LevelMap,
    Period,
    ValueRules,
    Write,
    clip,
    coverage_by_level,
    cut_periods,
    deletions,
    intersect,
    new_periods,
    normalize,
    plan_meetpunt,
    rewrite_times,
    state_points,
    statistic_points,
    subtract,
    targets,
)

RULES = ValueRules(decimals=2, valid_min=-50, valid_max=60, max_interval=300)
GAP = 450
H = 3600


def test_interval_algebra() -> None:
    assert normalize([(5, 7), (0, 3), (3, 4), (6, 9), (10, 10)]) == [(0, 4), (5, 9)]
    assert subtract([(0, 10)], [(2, 3), (5, 12)]) == [(0, 2), (3, 5)]
    assert intersect([(0, 5), (8, 12)], [(4, 9)]) == [(4, 5), (8, 9)]


# --------------------------------------------------------------------------- target time


def test_target_excludes_live_and_same_or_better_data() -> None:
    levels = LevelMap(
        [
            Period("sensor.a", 0, 2 * H, "import"),
            Period("sensor.a", 2 * H, 4 * H, "ha_hour"),
            Period("sensor.b", 6 * H, None, "live"),
        ]
    )
    samples = [(0, 100), (300, 100), (600, None)]  # import data 0 … 600
    samples += [(2 * H + i * 300, 50) for i in range(24)] + [(4 * H, None)]  # hour data
    cov = coverage_by_level(samples, GAP, levels)
    assert cov == {0: [(0, 600)], 2: [(2 * H, 4 * H)]}
    t = targets((0, 8 * H), levels, cov)
    # states may replace the hourly data, but not the import data or the live period
    assert t["ha_states"] == [(600, 6 * H)]
    assert t["ha_5min"] == [(600, 6 * H)]
    # hour data is not replaced by hour data
    assert t["ha_hour"] == [(600, 2 * H), (4 * H, 6 * H)]


def test_samples_outside_periods_count_as_full() -> None:
    cov = coverage_by_level([(0, 1), (100, None)], GAP, LevelMap([]))
    assert cov == {0: [(0, 100)]}


def test_held_value_capped_at_gap_after() -> None:
    cov = coverage_by_level([(0, 1), (1000, 2)], GAP, LevelMap([]))
    assert cov == {0: [(0, 450), (1000, 1450)]}


def test_level_priority_in_plan() -> None:
    """States decide their whole span, outages included; 5-minute data fills only before
    it, hourly data only where neither reaches."""
    levels = LevelMap([Period("sensor.a", 10 * H, None, "live")])
    states = state_points([(H, "1.0"), (2 * H, "unavailable"), (3 * H, "1.5")], 4 * H, RULES).points
    five = statistic_points([(s, 2.0) for s in range(0, 3 * H, 300)], 300, RULES).points
    hour = statistic_points([(s, 3.0) for s in range(0, 5 * H, H)], H, RULES).points
    writes = plan_meetpunt(
        (0, 10 * H),
        levels,
        {},
        {
            "ha_states": [EntityData("sensor.a", "ha_states", states, span=(H, 4 * H))],
            "ha_5min": [EntityData("sensor.a", "ha_5min", five)],
            "ha_hour": [EntityData("sensor.a", "ha_hour", hour)],
        },
        GAP,
    )
    by_source = {w.source: w.span for w in writes}
    assert by_source == {
        "ha_states": [(H, 4 * H)],
        "ha_5min": [(0, H)],
        "ha_hour": [(4 * H, 5 * H + 1)],  # to the end marker at 5 H
    }
    # the outage 2 H … 3 H is not filled by lower levels
    lower = [ts for w in writes if w.source != "ha_states" for ts, _ in w.points]
    assert not [ts for ts in lower if 2 * H <= ts < 3 * H]
    states_write = next(w for w in writes if w.source == "ha_states")
    assert (2 * H, None) in states_write.points
    ordered = sorted(new_periods(writes), key=lambda p: p.start)
    for p, q in itertools.pairwise(ordered):
        assert p.end is not None and p.end <= q.start


def test_ha_periods_block_lower_levels_on_later_runs() -> None:
    """An outage inside a stored ha_states period stays a gap: no samples there, but
    hourly data may not fill it."""
    levels = LevelMap([Period("sensor.a", 0, 2 * H, "ha_states")])
    cov = coverage_by_level([(0, 100), (H, None)], GAP, levels)  # outage from H
    t = targets((0, 3 * H), levels, cov)
    assert t["ha_hour"] == [(2 * H, 3 * H)]
    assert t["ha_5min"] == [(2 * H, 3 * H)]
    assert t["ha_states"] == [(2 * H, 3 * H)]
    # 5-minute periods do not block states
    levels = LevelMap([Period("sensor.a", 0, 2 * H, "ha_5min")])
    assert targets((0, 3 * H), levels, {})["ha_states"] == [(0, 3 * H)]


def test_later_entity_wins_overlap() -> None:
    old = state_points([(0, "1"), (2 * H, "1.5")], 3 * H, RULES).points
    new = state_points([(H, "2")], 3 * H, RULES).points
    writes = plan_meetpunt(
        (0, 3 * H),
        LevelMap([]),
        {},
        {
            "ha_states": [
                EntityData("sensor.old", "ha_states", old),
                EntityData("sensor.new", "ha_states", new),
            ]
        },
        GAP,
    )
    spans = {w.entity_id: w.span for w in writes}
    assert spans == {"sensor.old": [(0, H)], "sensor.new": [(H, 3 * H)]}


# --------------------------------------------------------------------------- points


def test_states_heartbeats_end_markers_and_range() -> None:
    conv = state_points(
        [(0, "1.234"), (700, "99"), (800, "unknown"), (900, "2"), (900, "3"), (1000, "3")],
        1300,
        RULES,
    )
    assert conv.points == [
        (0, 123),
        (300, 123),
        (600, 123),  # 700: out of range, the held value continues
        (800, None),
        (900, 300),  # same second: the last state wins; 1000 is no change
        (1200, 300),
    ]
    assert conv.out_of_range == 1


def test_held_mean_and_end_markers() -> None:
    rules = ValueRules(decimals=1, valid_min=None, valid_max=10, max_interval=1500)
    conv = statistic_points([(0, 1.0), (H, 2.0), (2 * H, None), (3 * H, 50.0)], H, rules)
    assert conv.points == [
        (0, 10),
        (1500, 10),
        (3000, 10),
        (H, 20),
        (H + 1500, 20),
        (H + 3000, 20),
        (2 * H, None),  # the next row has no mean: it counts as missing
    ]
    assert (conv.no_mean, conv.out_of_range) == (1, 1)


def test_clip_moves_held_value_to_target_start() -> None:
    pts = statistic_points([(0, 1.0)], H, RULES).points  # 0, 300, … 3300, end 3600
    assert clip(pts, [(1000, 1300), (3500, 4000)], GAP) == [
        (1000, 100),
        (1200, 100),
        (3500, 100),
        (3600, None),
    ]


def test_clip_drops_end_markers_that_end_nothing() -> None:
    assert clip([(0, None), (10, 5), (20, None), (30, None)], [(0, 100)], GAP) == [
        (10, 5),
        (20, None),
    ]


# --------------------------------------------------------------------------- replacing


def test_replace_lower_level_data() -> None:
    levels = LevelMap([Period("sensor.a", 0, 3 * H, "ha_hour")])
    write = Write("sensor.a", "ha_5min", [(H, 1), (H + 300, 1), (2 * H, None)], [(H, 2 * H)])
    dels = deletions([write], levels)
    assert dels == [(H, 2 * H)]
    # the hourly value still held at 2 H is written again there
    again = rewrite_times(dels, [write])
    assert again == [2 * H]
    periods = new_periods([write])
    assert periods == [Period("sensor.a", H, 2 * H, "ha_5min")]
    cut = cut_periods([Period("sensor.a", 0, 3 * H, "ha_hour")], periods)
    assert cut == [
        Period("sensor.a", 0, H, "ha_hour"),
        Period("sensor.a", H, 2 * H, "ha_5min"),
        Period("sensor.a", 2 * H, 3 * H, "ha_hour"),
    ]


def test_no_deletion_of_same_or_better_level() -> None:
    levels = LevelMap([Period("sensor.a", 0, H, "ha_5min"), Period("sensor.b", H, 2 * H, "import")])
    write = Write("sensor.a", "ha_5min", [(0, 1)], [(0, 2 * H)])
    assert deletions([write], levels) == []


def test_statistics_span_includes_trailing_end_marker() -> None:
    pts = statistic_points([(0, 1.0)], H, RULES).points
    assert EntityData("sensor.a", "ha_hour", pts).extent(GAP) == (0, H + 1)
    write = Write("sensor.a", "ha_hour", pts, [(0, H + 1)])
    assert new_periods([write]) == [Period("sensor.a", 0, H + 1, "ha_hour")]


def test_cut_periods_never_overlap_and_keep_live() -> None:
    existing = [
        Period("sensor.a", 0, 10 * H, "import"),
        Period("sensor.b", 10 * H, None, "live"),
    ]
    new = [
        Period("sensor.c", 2 * H, 3 * H, "ha_states"),
        Period("sensor.c", 3 * H, 4 * H, "ha_states"),
    ]
    cut = cut_periods(existing, new)
    assert cut == [
        Period("sensor.a", 0, 2 * H, "import"),
        Period("sensor.c", 2 * H, 4 * H, "ha_states"),
        Period("sensor.a", 4 * H, 10 * H, "import"),
        Period("sensor.b", 10 * H, None, "live"),
    ]
    for p, q in itertools.pairwise(cut):
        assert p.end is not None and p.end <= q.start


def test_rerun_plans_nothing() -> None:
    """After writing the plan, the same data has no target time left."""
    pts = state_points([(0, "1"), (5000, "2")], 2 * H, RULES).points
    data = {"ha_states": [EntityData("sensor.a", "ha_states", pts)]}
    first = plan_meetpunt((0, 2 * H), LevelMap([]), {}, data, GAP)
    assert first
    periods = new_periods(first)
    levels = LevelMap(periods)
    cov = coverage_by_level(first[0].points, GAP, levels)
    assert plan_meetpunt((0, 2 * H), levels, cov, data, GAP) == []
