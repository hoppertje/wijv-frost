/**
 * View state in the URL hash (spec §6.1): "#d=<dashboard>&r=<range>".
 * Range: a preset id ("24h", "season", …), "s:<season name>" or "<from>-<to>" (unix seconds).
 */
import { PRESETS, type PresetId, type RangeSpec } from "./timerange";

export interface HashState {
  dashboard: string | null;
  range: RangeSpec | null;
  /** Non-dashboard page ("sensoren", "status", …); null for the dashboard view. */
  page: string | null;
}

function isPreset(value: string): value is PresetId {
  return (PRESETS as readonly string[]).includes(value);
}

export function parseRange(value: string): RangeSpec | null {
  if (isPreset(value)) return { kind: "preset", preset: value };
  if (value.startsWith("s:") && value.length > 2) return { kind: "season", name: value.slice(2) };
  const m = /^(\d+)-(\d+)$/.exec(value);
  if (m !== null) {
    const from = Number(m[1]);
    const to = Number(m[2]);
    if (to > from) return { kind: "custom", from, to };
  }
  return null;
}

export function formatRange(range: RangeSpec): string {
  switch (range.kind) {
    case "preset":
      return range.preset;
    case "season":
      return `s:${range.name}`;
    case "custom":
      return `${String(Math.round(range.from))}-${String(Math.round(range.to))}`;
  }
}

export function parseHash(hash: string): HashState {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const r = params.get("r");
  return {
    dashboard: params.get("d"),
    range: r === null ? null : parseRange(r),
    page: params.get("p"),
  };
}

export function formatHash(state: HashState): string {
  const params = new URLSearchParams();
  if (state.page !== null) params.set("p", state.page);
  if (state.dashboard !== null) params.set("d", state.dashboard);
  if (state.range !== null) params.set("r", formatRange(state.range));
  return `#${params.toString()}`;
}
