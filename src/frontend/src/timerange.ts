/**
 * Time picker ranges (spec §6.2): presets, seasons and custom ranges.
 * All results are unix seconds; calendar logic runs in the HA time zone.
 */
import { zonedParts } from "./format";

export const PRESETS = ["6h", "24h", "7d", "30d", "season", "year"] as const;
export type PresetId = (typeof PRESETS)[number];

export type RangeSpec =
  | { kind: "preset"; preset: PresetId }
  | { kind: "season"; name: string }
  | { kind: "custom"; from: number; to: number };

export interface Season {
  name: string;
  start: string; // local date "YYYY-MM-DD", inclusive
  end: string; // local date "YYYY-MM-DD", inclusive
}

export interface ResolvedRange {
  from: number;
  to: number;
  /** The range ends at "now": auto-refresh applies. */
  live: boolean;
}

export const DEFAULT_RANGE: RangeSpec = { kind: "preset", preset: "24h" };

const RELATIVE: Partial<Record<PresetId, number>> = {
  "6h": 6 * 3600,
  "24h": 24 * 3600,
  "7d": 7 * 86400,
  "30d": 30 * 86400,
};

/** Offset of the zone from UTC at a moment, in seconds. */
function zoneOffset(ts: number, timeZone: string): number {
  const p = zonedParts(ts, timeZone);
  const asUtc = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) / 1000;
  return asUtc - Math.floor(ts);
}

/**
 * Unix seconds of a local wall-clock time in a zone. A time inside a DST
 * transition hour resolves to a nearby valid moment (never hit by midnight in NL).
 */
export function zonedToUnix(
  year: number,
  month: number,
  day: number,
  hour: number,
  minute: number,
  timeZone: string,
): number {
  const wall = Date.UTC(year, month - 1, day, hour, minute) / 1000;
  const first = wall - zoneOffset(wall, timeZone);
  const second = wall - zoneOffset(first, timeZone);
  return Math.min(first, second);
}

/** Today's local date "YYYY-MM-DD" in the zone. */
export function localDate(ts: number, timeZone: string): string {
  const p = zonedParts(ts, timeZone);
  return `${String(p.year)}-${String(p.month).padStart(2, "0")}-${String(p.day).padStart(2, "0")}`;
}

function parseDate(value: string): [number, number, number] {
  const [y, m, d] = value.split("-").map(Number);
  return [y ?? 1970, m ?? 1, d ?? 1];
}

/** Local midnight at the start of a date. */
export function startOfDate(value: string, timeZone: string): number {
  const [y, m, d] = parseDate(value);
  return zonedToUnix(y, m, d, 0, 0, timeZone);
}

/** Local midnight after a date (end of an inclusive date). */
export function endOfDate(value: string, timeZone: string): number {
  const [y, m, d] = parseDate(value);
  // Date.UTC normalises day overflow (31 + 1 → next month).
  const next = new Date(Date.UTC(y, m - 1, d + 1));
  return zonedToUnix(next.getUTCFullYear(), next.getUTCMonth() + 1, next.getUTCDate(), 0, 0, timeZone);
}

/**
 * "Dit seizoen": the season containing today; otherwise the most recent season
 * that has started (the last one before today). Null when there is none.
 */
export function currentSeason(seasons: readonly Season[], today: string): Season | null {
  let best: Season | null = null;
  for (const s of seasons) {
    if (s.start <= today && today <= s.end) return s;
    if (s.start <= today && (best === null || s.start > best.start)) best = s;
  }
  return best;
}

/** A season from local midnight of `start` to local midnight after `end`, capped at now. */
export function seasonRange(season: Season, now: number, timeZone: string): ResolvedRange {
  const from = startOfDate(season.start, timeZone);
  const end = endOfDate(season.end, timeZone);
  if (from < now && now < end) return { from, to: now, live: true };
  return { from, to: end, live: false };
}

/** Turn a range spec into from/to. Null when it cannot be resolved (unknown season). */
export function resolveRange(
  spec: RangeSpec,
  now: number,
  timeZone: string,
  seasons: readonly Season[],
): ResolvedRange | null {
  switch (spec.kind) {
    case "custom":
      return { from: spec.from, to: spec.to, live: false };
    case "season": {
      const season = seasons.find((s) => s.name === spec.name);
      return season === undefined ? null : seasonRange(season, now, timeZone);
    }
    case "preset": {
      const seconds = RELATIVE[spec.preset];
      if (seconds !== undefined) return { from: now - seconds, to: now, live: true };
      if (spec.preset === "year") {
        const p = zonedParts(now, timeZone);
        return { from: zonedToUnix(p.year, 1, 1, 0, 0, timeZone), to: now, live: true };
      }
      const season = currentSeason(seasons, localDate(now, timeZone));
      return season === null ? null : seasonRange(season, now, timeZone);
    }
  }
}

/** Value for an `<input type="datetime-local">` ("YYYY-MM-DDTHH:MM") in the zone. */
export function toLocalInput(ts: number, timeZone: string): string {
  const p = zonedParts(ts, timeZone);
  const pad = (n: number): string => String(n).padStart(2, "0");
  return `${String(p.year)}-${pad(p.month)}-${pad(p.day)}T${pad(p.hour)}:${pad(p.minute)}`;
}

/** Parse a datetime-local value in the zone; null when malformed. */
export function fromLocalInput(value: string, timeZone: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(value);
  if (m === null) return null;
  const [y, mo, d, h, mi] = m.slice(1).map(Number) as [number, number, number, number, number];
  return zonedToUnix(y, mo, d, h, mi, timeZone);
}
