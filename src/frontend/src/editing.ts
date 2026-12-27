/** Pure helpers for the editors: ids, panel moves, number fields, bands, replace suggestions. */
import type { Band, DashboardConfig, HaEntity, PanelConfig } from "./api";

/** Id from a name: lowercase, accents removed, other characters → "_", suffix _2, _3 if taken. */
export function slugify(name: string, taken: ReadonlySet<string>): string {
  const base =
    name
      .normalize("NFKD")
      .replace(/[̀-ͯ]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "") || "dashboard";
  let id = base;
  for (let n = 2; taken.has(id); n++) id = `${base}_${String(n)}`;
  return id;
}

/** First free panel id "p1", "p2", … of a dashboard. */
export function nextPanelId(dashboard: DashboardConfig): string {
  const ids = new Set(dashboard.panels.map((p) => p.id));
  let n = 1;
  while (ids.has(`p${String(n)}`)) n++;
  return `p${String(n)}`;
}

/** The panels with the one at `index` moved by `delta` places (unchanged at the ends). */
export function movePanel(panels: readonly PanelConfig[], index: number, delta: number): PanelConfig[] {
  const target = index + delta;
  const out = [...panels];
  if (target < 0 || target >= out.length || index < 0 || index >= out.length) return out;
  const [item] = out.splice(index, 1);
  if (item !== undefined) out.splice(target, 0, item);
  return out;
}

/**
 * A number typed in a form field ("1,5" and "1.5" both work).
 * Returns null for an empty field and undefined for text that is not a number.
 */
export function parseNumber(text: string): number | null | undefined {
  const t = text.trim().replace(",", ".");
  if (t === "") return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : undefined;
}

/** Pairs of band indexes that overlap (`from` inclusive, `to` exclusive), spec §3.6. */
export function bandOverlaps(bands: readonly Band[]): [number, number][] {
  const out: [number, number][] = [];
  for (let i = 0; i < bands.length; i++) {
    for (let j = i + 1; j < bands.length; j++) {
      const a = bands[i];
      const b = bands[j];
      if (a !== undefined && b !== undefined && a.from < b.to && b.from < a.to) out.push([i, j]);
    }
  }
  return out;
}

function bigrams(text: string): Map<string, number> {
  const t = text.toLowerCase().replace(/^[a-z_]+\./, "").replace(/[^a-z0-9]+/g, " ");
  const out = new Map<string, number>();
  for (let i = 0; i < t.length - 1; i++) {
    const g = t.slice(i, i + 2);
    out.set(g, (out.get(g) ?? 0) + 1);
  }
  return out;
}

/** Dice coefficient on character bigrams (0 … 1); the entity domain ("sensor.") is ignored. */
export function similarity(a: string, b: string): number {
  const x = bigrams(a);
  const y = bigrams(b);
  let total = 0;
  let common = 0;
  for (const n of x.values()) total += n;
  for (const [g, n] of y) {
    total += n;
    common += Math.min(n, x.get(g) ?? 0);
  }
  return total === 0 ? 0 : (2 * common) / total;
}

/**
 * Replace suggestions (spec §6.4): unlinked entities, ranked by an even mix of
 * recency (`created_at`, newest first; unknown counts as oldest) and name similarity
 * to the old entity id and the meetpunt name.
 */
export function rankSuggestions(
  entities: readonly HaEntity[],
  oldEntityId: string | null,
  meetpuntName: string,
): HaEntity[] {
  const candidates = entities.filter((e) => e.linked_to === null);
  const times = candidates.map((e) => e.created_at).filter((t): t is number => t !== null);
  const newest = Math.max(...times);
  const oldest = Math.min(...times);
  // Linear in time between the oldest and newest entity; equal times rank equally.
  const recency = (e: HaEntity): number =>
    e.created_at === null ? 0 : newest === oldest ? 1 : (e.created_at - oldest) / (newest - oldest);
  const score = (e: HaEntity): number => {
    const sim = Math.max(
      oldEntityId === null ? 0 : similarity(e.entity_id, oldEntityId),
      similarity(e.name, meetpuntName),
    );
    return 0.5 * sim + 0.5 * recency(e);
  };
  return candidates
    .map((e) => ({ e, s: score(e) }))
    .sort((a, b) => b.s - a.s || a.e.name.localeCompare(b.e.name))
    .map((x) => x.e);
}

/** Items grouped by a label, groups in first-seen order; `null` group last. */
/** "Buiten gebruik": disabled and no current entity link (spec §3.6). */
export function isRetired(m: { enabled: boolean; entities: readonly { to: string | null }[] }): boolean {
  return !m.enabled && m.entities.every((p) => p.to !== null);
}

export function groupBy<T>(items: readonly T[], label: (item: T) => string | null): [string | null, T[]][] {
  const groups = new Map<string | null, T[]>();
  for (const item of items) {
    const g = label(item);
    const list = groups.get(g);
    if (list === undefined) groups.set(g, [item]);
    else list.push(item);
  }
  const out = [...groups.entries()].filter(([g]) => g !== null);
  const none = groups.get(null);
  if (none !== undefined) out.push([null, none]);
  return out;
}
