import { describe, expect, it } from "vitest";

import {
  formatAge,
  formatAxisTick,
  formatDate,
  formatDateTime,
  formatNumber,
  formatTime,
} from "../../src/frontend/src/format";

const AMS = "Europe/Amsterdam";
const utc = (iso: string): number => Date.parse(iso) / 1000;

describe("formatNumber (nl-NL)", () => {
  it("uses a decimal comma and fixed decimals", () => {
    expect(formatNumber(-1.25, 2)).toBe("-1,25");
    expect(formatNumber(3, 1)).toBe("3,0");
    expect(formatNumber(2.456, 2)).toBe("2,46");
    expect(formatNumber(87, 0)).toBe("87");
  });

  it("groups thousands with a dot", () => {
    expect(formatNumber(1234.5, 1)).toBe("1.234,5");
  });

  it("does not show negative zero", () => {
    expect(formatNumber(-0.001, 2)).toBe("0,00");
  });
});

describe("date and time (HA time zone)", () => {
  it("formats dd-mm-yyyy and a 24-hour clock in winter time", () => {
    expect(formatDateTime(utc("2025-01-15T23:30:00Z"), AMS)).toBe("16-01-2025 00:30");
  });

  it("formats in summer time", () => {
    const ts = utc("2025-07-01T12:05:00Z");
    expect(formatDate(ts, AMS)).toBe("01-07-2025");
    expect(formatTime(ts, AMS)).toBe("14:05");
  });

  it("follows the DST switch", () => {
    expect(formatTime(utc("2025-03-30T00:59:00Z"), AMS)).toBe("01:59");
    expect(formatTime(utc("2025-03-30T01:00:00Z"), AMS)).toBe("03:00");
    expect(formatTime(utc("2025-10-26T00:30:00Z"), AMS)).toBe("02:30");
    expect(formatTime(utc("2025-10-26T01:30:00Z"), AMS)).toBe("02:30");
  });

  it("uses the given zone, not the browser's", () => {
    const ts = utc("2025-07-01T23:00:00Z");
    expect(formatDateTime(ts, "UTC")).toBe("01-07-2025 23:00");
    expect(formatDateTime(ts, AMS)).toBe("02-07-2025 01:00");
  });

  it("shows midnight as 00:00", () => {
    expect(formatTime(utc("2025-01-01T23:00:00Z"), AMS)).toBe("00:00");
  });
});

describe("formatAxisTick", () => {
  const ts = utc("2025-07-01T12:05:00Z");
  it("shows the time for short spans and the date at midnight", () => {
    expect(formatAxisTick(ts, 86400, AMS)).toBe("14:05");
    expect(formatAxisTick(utc("2025-06-30T22:00:00Z"), 86400, AMS)).toBe("01-07");
  });
  it("shows the date for medium spans and month-year for long spans", () => {
    expect(formatAxisTick(ts, 7 * 86400, AMS)).toBe("14:05");
    expect(formatAxisTick(ts, 30 * 86400, AMS)).toBe("01-07");
    expect(formatAxisTick(ts, 2 * 365 * 86400, AMS)).toBe("07-2025");
  });
});

describe("formatAge", () => {
  const now = 1_000_000;
  it("formats seconds, minutes, hours and days", () => {
    expect(formatAge(now - 10, now)).toBe("zojuist");
    expect(formatAge(now - 180, now)).toBe("3 min geleden");
    expect(formatAge(now - 2 * 3600 - 5, now)).toBe("2 uur geleden");
    expect(formatAge(now - 86400, now)).toBe("1 dag geleden");
    expect(formatAge(now - 4 * 86400, now)).toBe("4 dagen geleden");
  });
});
