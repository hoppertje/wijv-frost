import { describe, expect, it } from "vitest";

import type { HaEntity } from "../../src/frontend/src/api";
import { bandOverlaps, parseNumber, rankSuggestions, slugify } from "../../src/frontend/src/editing";

const entity = (entity_id: string, name: string, created_at: number | null, linked_to: string | null = null): HaEntity => ({
  entity_id,
  name,
  unit: "°C",
  device_class: "temperature",
  state: "1",
  created_at,
  linked_to,
});

describe("bandOverlaps", () => {
  it("treats to as exclusive", () => {
    const bands = [
      { from: -20, to: 3, deadband: 0.02, min_interval: 10 },
      { from: 3, to: 10, deadband: 0.1, min_interval: 60 },
    ];
    expect(bandOverlaps(bands)).toEqual([]);
    expect(bandOverlaps([...bands, { from: 9, to: 12, deadband: 1, min_interval: 60 }])).toEqual([[1, 2]]);
  });
});

describe("rankSuggestions", () => {
  it("drops linked entities and prefers new, similar names", () => {
    const list = [
      entity("sensor.buiten_temp", "Buiten temperatuur", 100),
      entity("sensor.shelly_n_temperature_2", "Shelly N temperatuur 2", 300),
      entity("sensor.z_2", "Z 2", 200, "zuid_2"),
      entity("sensor.keuken", "Keuken", null),
    ];
    const ranked = rankSuggestions(list, "sensor.n_2", "Noord 2 – ijsvloer").map((e) => e.entity_id);
    expect(ranked).toEqual(["sensor.shelly_n_temperature_2", "sensor.buiten_temp", "sensor.keuken"]);
  });

  it("lets name similarity decide when entities are equally new", () => {
    const list = [entity("sensor.buiten_temperatuur", "Buiten temperatuur", 100), entity("sensor.shelly_n_2", "Shelly N 2", 100)];
    expect(rankSuggestions(list, "sensor.n_2", "Noord 2")[0]?.entity_id).toBe("sensor.shelly_n_2");
  });
});

describe("form helpers", () => {
  it("parses numbers with a decimal comma and makes unique ids", () => {
    expect(parseNumber("1,5")).toBe(1.5);
    expect(parseNumber(" ")).toBeNull();
    expect(parseNumber("abc")).toBeUndefined();
    expect(slugify("IJsbaan Één", new Set(["ijsbaan_een"]))).toBe("ijsbaan_een_2");
  });
});
