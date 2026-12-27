/**
 * nl-NL formatting of numbers, dates and ages (spec N5, §6.1).
 * Timestamps are unix seconds; dates are shown in the HA time zone.
 */
import { nl } from "./strings";

const numberFormats = new Map<number, Intl.NumberFormat>();

/** A value with a fixed number of decimals and a decimal comma ("-1,25"). */
export function formatNumber(value: number, decimals: number): string {
  let fmt = numberFormats.get(decimals);
  if (fmt === undefined) {
    fmt = new Intl.NumberFormat("nl-NL", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
    numberFormats.set(decimals, fmt);
  }
  // Avoid "-0,00" for tiny negative values.
  const out = fmt.format(value);
  return /^-0(,0*)?$/.test(out) ? out.slice(1) : out;
}

export interface ZonedParts {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
  second: number;
}

const partFormats = new Map<string, Intl.DateTimeFormat>();

function partFormat(timeZone: string): Intl.DateTimeFormat {
  let fmt = partFormats.get(timeZone);
  if (fmt === undefined) {
    fmt = new Intl.DateTimeFormat("en-US", {
      timeZone,
      hourCycle: "h23",
      year: "numeric",
      month: "numeric",
      day: "numeric",
      hour: "numeric",
      minute: "numeric",
      second: "numeric",
    });
    partFormats.set(timeZone, fmt);
  }
  return fmt;
}

/** Calendar fields of a unix timestamp in a time zone. */
export function zonedParts(ts: number, timeZone: string): ZonedParts {
  const out: ZonedParts = { year: 0, month: 0, day: 0, hour: 0, minute: 0, second: 0 };
  for (const p of partFormat(timeZone).formatToParts(new Date(ts * 1000))) {
    if (p.type in out) {
      out[p.type as keyof ZonedParts] = Number(p.value);
    }
  }
  if (out.hour === 24) out.hour = 0;
  return out;
}

const pad = (n: number): string => String(n).padStart(2, "0");

/** "dd-mm-yyyy" */
export function formatDate(ts: number, timeZone: string): string {
  const p = zonedParts(ts, timeZone);
  return `${pad(p.day)}-${pad(p.month)}-${String(p.year)}`;
}

/** "HH:MM" (24-hour clock) */
export function formatTime(ts: number, timeZone: string): string {
  const p = zonedParts(ts, timeZone);
  return `${pad(p.hour)}:${pad(p.minute)}`;
}

/** "dd-mm-yyyy HH:MM" */
export function formatDateTime(ts: number, timeZone: string): string {
  return `${formatDate(ts, timeZone)} ${formatTime(ts, timeZone)}`;
}

/**
 * Time-axis tick label; the detail depends on the visible span.
 * ≤ 14 days: "HH:MM" ("dd-mm" at midnight); ≤ 1 year: "dd-mm"; longer: "mm-yyyy".
 */
export function formatAxisTick(ts: number, spanSeconds: number, timeZone: string): string {
  const p = zonedParts(ts, timeZone);
  if (spanSeconds <= 14 * 86400) {
    return p.hour === 0 && p.minute === 0
      ? `${pad(p.day)}-${pad(p.month)}`
      : `${pad(p.hour)}:${pad(p.minute)}`;
  }
  if (spanSeconds <= 366 * 86400) {
    return `${pad(p.day)}-${pad(p.month)}`;
  }
  return `${pad(p.month)}-${String(p.year)}`;
}

/** "zojuist", "3 min geleden", "2 uur geleden", "4 dagen geleden". */
export function formatAge(ts: number, now: number): string {
  const s = Math.max(0, now - ts);
  if (s < 60) return nl.ageNow;
  if (s < 3600) return nl.ageMinutes(Math.floor(s / 60));
  if (s < 86400) return nl.ageHours(Math.floor(s / 3600));
  return nl.ageDays(Math.floor(s / 86400));
}

/** The browser's own time zone, used while HA's is unknown. */
export function browserTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}
