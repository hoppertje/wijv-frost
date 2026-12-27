import { describe, expect, it } from "vitest";

import type { MeetpuntConfig, SaveRules, UnitPresets } from "../../src/frontend/src/api";
import { editRules, rulesFor, withDetail } from "../../src/frontend/src/presets";

const rules = (deadband: number, min_interval: number, bands: SaveRules["bands"] = []): SaveRules => ({
  deadband,
  min_interval,
  bands,
});

const PRESETS: UnitPresets[] = [
  {
    unit: "°C",
    high: rules(0.05, 30),
    normal: rules(0.1, 60, [{ from: -20, to: 3, deadband: 0.02, min_interval: 10 }]),
    low: rules(0.2, 600, [{ from: -20, to: 3, deadband: 0.05, min_interval: 400 }]),
  },
  { unit: "W/m²", high: rules(2.5, 30), normal: rules(5, 60), low: rules(10, 120) },
  { unit: null, high: rules(0.05, 30), normal: rules(0.1, 60), low: rules(0.2, 120) },
];

const meetpunt = (patch: Partial<MeetpuntConfig> = {}): MeetpuntConfig => ({
  key: "n_2",
  name: "Noord 2",
  group: null,
  entities: [],
  unit: "°C",
  decimals: 2,
  enabled: true,
  detail: "normal",
  max_interval: 300,
  stale_timeout: null,
  valid_min: null,
  valid_max: null,
  ...patch,
});

describe("rulesFor", () => {
  it("uses the unit's preset, the null entry for other units, and normalises spellings", () => {
    expect(rulesFor(meetpunt(), PRESETS).bands).toHaveLength(1);
    expect(rulesFor(meetpunt({ unit: "ppm", detail: "low" }), PRESETS).deadband).toBe(0.2);
    expect(rulesFor(meetpunt({ unit: "W/m^2", detail: "high" }), PRESETS).deadband).toBe(2.5);
  });

  it("caps preset intervals at max_interval", () => {
    const r = rulesFor(meetpunt({ detail: "low" }), PRESETS);
    expect(r.min_interval).toBe(300);
    expect(r.bands[0]?.min_interval).toBe(300);
  });

  it("uses a custom meetpunt's own values", () => {
    const m = meetpunt({ detail: "custom", deadband: 0.3, min_interval: 20, bands: [] });
    expect(rulesFor(m, PRESETS)).toEqual(rules(0.3, 20));
  });
});

describe("withDetail and editRules", () => {
  it("custom starts from the preset; a preset drops the own values", () => {
    const custom = withDetail(meetpunt(), "custom", PRESETS);
    expect(custom).toMatchObject({ detail: "custom", deadband: 0.1, min_interval: 60 });
    expect(custom.bands).toHaveLength(1);
    const back = withDetail(custom, "low", PRESETS);
    expect(back.detail).toBe("low");
    expect("deadband" in back || "min_interval" in back || "bands" in back).toBe(false);
  });

  it("editing a rule of a preset meetpunt makes it custom with the preset's other values", () => {
    const edited = editRules(meetpunt(), { deadband: 0.5 }, PRESETS);
    expect(edited).toMatchObject({ detail: "custom", deadband: 0.5, min_interval: 60 });
    expect(edited.bands).toHaveLength(1);
  });
});
