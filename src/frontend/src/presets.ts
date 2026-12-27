/** Detail presets (spec §3.6, §4.2): which save rules a meetpunt uses, and switching level. */

import type { Detail, DetailLevel, MeetpuntConfig, SaveRules, UnitPresets } from "./api";

export const LEVELS: readonly DetailLevel[] = ["high", "normal", "low"];

const UNIT_ALIASES: Record<string, string> = { "W/m^2": "W/m²", "W/m2": "W/m²" };

export function normalizeUnit(unit: string | null): string | null {
  return unit === null ? null : (UNIT_ALIASES[unit] ?? unit);
}

/** The preset entry for a unit: its own, else the one for other units (`unit: null`). */
export function presetsFor(unit: string | null, presets: readonly UnitPresets[]): UnitPresets | undefined {
  const u = normalizeUnit(unit);
  return presets.find((p) => p.unit === u) ?? presets.find((p) => p.unit === null);
}

const copy = (r: SaveRules): SaveRules => ({ ...r, bands: r.bands.map((b) => ({ ...b })) });

/** The rules in use: the meetpunt's own when custom, else its preset (capped at max_interval). */
export function rulesFor(m: MeetpuntConfig, presets: readonly UnitPresets[]): SaveRules {
  if (m.detail === "custom") {
    return { deadband: m.deadband ?? 0, min_interval: m.min_interval ?? 1, bands: (m.bands ?? []).map((b) => ({ ...b })) };
  }
  const entry = presetsFor(m.unit, presets);
  if (entry === undefined) return { deadband: 0, min_interval: 1, bands: [] };
  const r = copy(entry[m.detail]);
  const cap = m.max_interval;
  return {
    deadband: r.deadband,
    min_interval: Math.min(r.min_interval, cap),
    bands: r.bands.map((b) => ({ ...b, min_interval: Math.min(b.min_interval, cap) })),
  };
}

/**
 * The meetpunt with another detail level. "custom" starts from the rules in use now;
 * a preset drops the own values (the file may not hold them then).
 */
export function withDetail(m: MeetpuntConfig, detail: Detail, presets: readonly UnitPresets[]): MeetpuntConfig {
  if (detail === "custom") {
    const rules = rulesFor(m, presets);
    return { ...m, detail, deadband: rules.deadband, min_interval: rules.min_interval, bands: rules.bands };
  }
  const next: MeetpuntConfig = { ...m, detail };
  delete next.deadband;
  delete next.min_interval;
  delete next.bands;
  return next;
}

/** Edit one of the save rules: a preset meetpunt becomes custom, starting from its preset. */
export function editRules(m: MeetpuntConfig, patch: Partial<SaveRules>, presets: readonly UnitPresets[]): MeetpuntConfig {
  const base = m.detail === "custom" ? m : withDetail(m, "custom", presets);
  return { ...base, ...patch };
}
