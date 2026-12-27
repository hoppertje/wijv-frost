import { describe, expect, it } from "vitest";

import { formatHash, parseHash } from "../../src/frontend/src/hashstate";
import { nl } from "../../src/frontend/src/strings";
import {
  currentSeason,
  endOfDate,
  fromLocalInput,
  localDate,
  resolveRange,
  type Season,
  startOfDate,
  toLocalInput,
  zonedToUnix,
} from "../../src/frontend/src/timerange";

const AMS = "Europe/Amsterdam";
const utc = (iso: string): number => Date.parse(iso) / 1000;

const SEASONS: Season[] = [
  { name: "Seizoen 2024/25", start: "2024-11-01", end: "2025-03-31" },
  { name: "Seizoen 2025/26", start: "2025-11-01", end: "2026-03-31" },
];

describe("local time in the HA zone", () => {
  it("converts local midnight in winter and summer", () => {
    expect(zonedToUnix(2025, 11, 1, 0, 0, AMS)).toBe(utc("2025-10-31T23:00:00Z"));
    expect(zonedToUnix(2025, 7, 1, 0, 0, AMS)).toBe(utc("2025-06-30T22:00:00Z"));
  });

  it("gives 23 h and 25 h days at the DST switches", () => {
    expect(endOfDate("2025-03-30", AMS) - startOfDate("2025-03-30", AMS)).toBe(23 * 3600);
    expect(endOfDate("2025-10-26", AMS) - startOfDate("2025-10-26", AMS)).toBe(25 * 3600);
  });

  it("ends an inclusive date at the next local midnight, also across a year", () => {
    expect(endOfDate("2026-03-31", AMS)).toBe(utc("2026-03-31T22:00:00Z"));
    expect(endOfDate("2025-12-31", AMS)).toBe(utc("2025-12-31T23:00:00Z"));
  });

  it("reads the local date, not the UTC date", () => {
    expect(localDate(utc("2026-03-31T22:30:00Z"), AMS)).toBe("2026-04-01");
    expect(localDate(utc("2026-03-31T22:30:00Z"), "UTC")).toBe("2026-03-31");
  });

  it("round-trips datetime-local input values", () => {
    const ts = utc("2025-07-01T12:05:00Z");
    expect(toLocalInput(ts, AMS)).toBe("2025-07-01T14:05");
    expect(fromLocalInput("2025-07-01T14:05", AMS)).toBe(ts);
    expect(fromLocalInput("nonsense", AMS)).toBeNull();
  });
});

describe("currentSeason ('Dit seizoen')", () => {
  it("picks the season containing today, start and end inclusive", () => {
    expect(currentSeason(SEASONS, "2025-11-01")?.name).toBe("Seizoen 2025/26");
    expect(currentSeason(SEASONS, "2026-03-31")?.name).toBe("Seizoen 2025/26");
  });

  it("falls back to the most recent past season between seasons", () => {
    expect(currentSeason(SEASONS, "2025-07-15")?.name).toBe("Seizoen 2024/25");
    expect(currentSeason(SEASONS, "2026-08-01")?.name).toBe("Seizoen 2025/26");
  });

  it("is null before the first season or without seasons", () => {
    expect(currentSeason(SEASONS, "2024-01-01")).toBeNull();
    expect(currentSeason([], "2025-01-01")).toBeNull();
  });
});

describe("resolveRange", () => {
  const now = utc("2026-01-15T10:00:00Z");

  it("resolves relative presets ending at now", () => {
    expect(resolveRange({ kind: "preset", preset: "6h" }, now, AMS, SEASONS)).toEqual({
      from: now - 6 * 3600,
      to: now,
      live: true,
    });
    expect(resolveRange({ kind: "preset", preset: "24h" }, now, AMS, [])?.from).toBe(now - 86400);
    expect(resolveRange({ kind: "preset", preset: "7d" }, now, AMS, [])?.from).toBe(now - 7 * 86400);
    expect(resolveRange({ kind: "preset", preset: "30d" }, now, AMS, [])?.from).toBe(
      now - 30 * 86400,
    );
  });

  it("starts 'Dit jaar' at local new year", () => {
    expect(resolveRange({ kind: "preset", preset: "year" }, now, AMS, [])).toEqual({
      from: utc("2025-12-31T23:00:00Z"),
      to: now,
      live: true,
    });
  });

  it("runs the current season up to now (live)", () => {
    expect(resolveRange({ kind: "preset", preset: "season" }, now, AMS, SEASONS)).toEqual({
      from: utc("2025-10-31T23:00:00Z"),
      to: now,
      live: true,
    });
  });

  it("shows a whole past season, end date inclusive", () => {
    const summer = utc("2025-07-15T10:00:00Z");
    expect(resolveRange({ kind: "preset", preset: "season" }, summer, AMS, SEASONS)).toEqual({
      from: utc("2024-10-31T23:00:00Z"),
      to: utc("2025-03-31T22:00:00Z"),
      live: false,
    });
  });

  it("treats the last local evening of a season as inside it", () => {
    const lastEvening = utc("2026-03-31T21:30:00Z"); // 23:30 local
    expect(resolveRange({ kind: "preset", preset: "season" }, lastEvening, AMS, SEASONS)?.live).toBe(
      true,
    );
    const nextDay = utc("2026-03-31T22:30:00Z"); // 00:30 local, 1 April
    expect(resolveRange({ kind: "preset", preset: "season" }, nextDay, AMS, SEASONS)).toEqual({
      from: utc("2025-10-31T23:00:00Z"),
      to: utc("2026-03-31T22:00:00Z"),
      live: false,
    });
  });

  it("resolves a named season and returns null for an unknown one", () => {
    expect(
      resolveRange({ kind: "season", name: "Seizoen 2024/25" }, now, AMS, SEASONS)?.to,
    ).toBe(utc("2025-03-31T22:00:00Z"));
    expect(resolveRange({ kind: "season", name: "Weg" }, now, AMS, SEASONS)).toBeNull();
    expect(resolveRange({ kind: "preset", preset: "season" }, now, AMS, [])).toBeNull();
  });

  it("keeps a custom range as is", () => {
    expect(resolveRange({ kind: "custom", from: 10, to: 20 }, now, AMS, [])).toEqual({
      from: 10,
      to: 20,
      live: false,
    });
  });
});

describe("hash state and labels", () => {
  it("round-trips dashboard and range", () => {
    for (const range of [
      { kind: "preset", preset: "7d" } as const,
      { kind: "season", name: "Seizoen 2025/26" } as const,
      { kind: "custom", from: 1735689600, to: 1735776000 } as const,
    ]) {
      const hash = formatHash({ page: null, dashboard: "ijsbaan", range });
      expect(parseHash(hash)).toEqual({ page: null, dashboard: "ijsbaan", range });
    }
    expect(parseHash("#r=bogus").range).toBeNull();
  });

  it("labels resolutions", () => {
    expect(nl.resolutionBucket(900)).toBe("per 15 min");
    expect(nl.resolutionBucket(3600)).toBe("per uur");
    expect(nl.resolutionBucket(10800)).toBe("per 3 uur");
    expect(nl.resolutionBucket(86400)).toBe("per dag");
  });
});
