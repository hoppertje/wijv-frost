import { describe, expect, it } from "vitest";

import type { ImportSource } from "../../src/frontend/src/api";
import {
  chooseNew,
  defUnit,
  type ExistingMeetpunt,
  type MappingState,
  payload,
  setChoice,
  sortSources,
  targetOptions,
  uniqueKey,
} from "../../src/frontend/src/importmapping";

function src(source: string, unit: string | null, first: number, name: string | null = null): ImportSource {
  const key = source.split(".")[1] ?? source;
  return {
    source,
    friendly_name: name,
    unit,
    count: 10,
    first,
    last: first + 100,
    non_numeric: 0,
    mapping: null,
    suggested: { name: name ?? key, key },
  };
}

const existing: ExistingMeetpunt[] = [
  { key: "noord_1", name: "Noord 1", unit: "°C", group: "IJsvloer" },
  { key: "zon", name: "Zon", unit: "W/m²", group: null },
];

describe("import mapping", () => {
  it("offers only meetpunten with the same unit, aliases included", () => {
    const sources = [src("sensor.a", "°C", 1), src("sensor.b", "W/m^2", 2)];
    const state: MappingState = { mapping: {}, defs: [] };
    expect(targetOptions(sources[0]!, state, sources, existing).map((o) => o.key)).toEqual(["noord_1"]);
    expect(targetOptions(sources[1]!, state, sources, existing).map((o) => o.key)).toEqual(["zon"]);
  });

  it("creates a new meetpunt with a unique key and offers it to sources of that unit", () => {
    const a = src("sensor.a", "°C", 1, "Noord 1");
    const b = src("sensor.b", "°C", 5, "Noord 1");
    a.suggested.key = "noord_1";
    b.suggested.key = "noord_1";
    const sources = [a, b];
    let state: MappingState = { mapping: {}, defs: [] };
    state = chooseNew(state, a, ["noord_1"]);
    expect(state.mapping["sensor.a"]).toBe("noord_1_2");
    state = chooseNew(state, b, ["noord_1"]);
    expect(state.mapping["sensor.b"]).toBe("noord_1_3");
    const keys = targetOptions(b, state, sources, existing).map((o) => o.key);
    expect(keys).toContain("noord_1_2");
    // b points elsewhere; its own new meetpunt is dropped from the payload.
    state = setChoice(state, "sensor.b", "noord_1_2");
    expect(payload(state).new_meetpunten.map((d) => d.key)).toEqual(["noord_1_2"]);
  });

  it("takes a def's unit from its earliest source when not given", () => {
    const sources = [src("sensor.late", "W/m^2", 9), src("sensor.early", "°C", 1)];
    const def = { key: "x", name: "X", group: null, unit: null, decimals: null, valid_min: null, valid_max: null };
    expect(defUnit(def, sources, {})).toBeUndefined();
    expect(defUnit(def, sources, { "sensor.late": "x" })).toBe("W/m²");
    expect(defUnit(def, sources, { "sensor.late": "x", "sensor.early": "x" })).toBe("°C");
  });

  it("sorts mapped sources by meetpunt and time, skipped ones by name", () => {
    const sources = [
      src("sensor.z", "°C", 1, "Zeta"),
      src("sensor.b2", "°C", 50),
      src("sensor.a", "°C", 1, "Alpha"),
      src("sensor.b1", "°C", 10),
    ];
    const mapping = { "sensor.b1": "noord_1", "sensor.b2": "noord_1", "sensor.z": null, "sensor.a": null };
    const order = sortSources(sources, mapping, (k) => k).map((s) => s.source);
    expect(order).toEqual(["sensor.b1", "sensor.b2", "sensor.a", "sensor.z"]);
  });

  it("makes keys unique", () => {
    expect(uniqueKey("a", new Set())).toBe("a");
    expect(uniqueKey("a", new Set(["a", "a_2"]))).toBe("a_3");
  });
});
