/**
 * Pure logic of the import mapping table (spec §3.7): table state, unit compatibility,
 * new meetpunten and the request payload. No I/O.
 */
import type { ImportMapping, ImportSource, NewMeetpuntDef } from "./api";

/** Known spellings of the same unit (backend `UNIT_ALIASES`). */
const UNIT_ALIASES: Readonly<Record<string, string>> = { "W/m^2": "W/m²", "W/m2": "W/m²" };

export function normalizeUnit(unit: string | null): string | null {
  return unit === null ? null : (UNIT_ALIASES[unit] ?? unit);
}

/** What the user has chosen: source → meetpunt key (null = skip), plus meetpunten to create. */
export interface MappingState {
  mapping: ImportMapping;
  /** Meetpunten to create; may hold defs no source points at any more (dropped in the payload). */
  defs: NewMeetpuntDef[];
}

export interface ExistingMeetpunt {
  key: string;
  name: string;
  unit: string | null;
  group: string | null;
}

/**
 * Unit of a meetpunt to create: its own unit, else the unit of its earliest mapped source.
 * `undefined`: not known yet (no unit given, no source mapped).
 */
export function defUnit(
  def: NewMeetpuntDef,
  sources: readonly ImportSource[],
  mapping: ImportMapping,
): string | null | undefined {
  if (def.unit !== null) return normalizeUnit(def.unit);
  let earliest: ImportSource | undefined;
  for (const s of sources) {
    if (mapping[s.source] !== def.key) continue;
    if (earliest === undefined || s.first < earliest.first || (s.first === earliest.first && s.source < earliest.source)) {
      earliest = s;
    }
  }
  return earliest === undefined ? undefined : normalizeUnit(earliest.unit);
}

export interface TargetOption {
  key: string;
  name: string;
  isNew: boolean;
}

/** Meetpunten a source can go to: existing and to-create ones with the same unit. */
export function targetOptions(
  source: ImportSource,
  state: MappingState,
  sources: readonly ImportSource[],
  existing: readonly ExistingMeetpunt[],
): TargetOption[] {
  const unit = normalizeUnit(source.unit);
  const out: TargetOption[] = existing
    .filter((m) => normalizeUnit(m.unit) === unit)
    .map((m) => ({ key: m.key, name: m.name, isNew: false }));
  const taken = new Set(existing.map((m) => m.key));
  for (const d of state.defs) {
    if (taken.has(d.key)) continue;
    // The source's own choice counts: drop it so the def's unit is not decided by this source alone.
    const others = { ...state.mapping, [source.source]: null };
    const u = defUnit(d, sources, others);
    if (u === undefined || u === unit) out.push({ key: d.key, name: d.name, isNew: true });
  }
  out.sort((a, b) => a.name.localeCompare(b.name, "nl"));
  return out;
}

/** `base`, or `base_2`, `base_3`, … if taken (backend `make_key`). */
export function uniqueKey(base: string, taken: ReadonlySet<string>): string {
  let key = base;
  for (let n = 2; taken.has(key); n++) key = `${base}_${String(n)}`;
  return key;
}

export function setChoice(state: MappingState, source: string, key: string | null): MappingState {
  return { ...state, mapping: { ...state.mapping, [source]: key } };
}

/** Map a source to a new meetpunt, pre-filled from its suggested name and key. */
export function chooseNew(state: MappingState, source: ImportSource, existingKeys: Iterable<string>): MappingState {
  const taken = new Set([...existingKeys, ...state.defs.map((d) => d.key)]);
  const def: NewMeetpuntDef = {
    key: uniqueKey(source.suggested.key, taken),
    name: source.suggested.name,
    group: null,
    unit: normalizeUnit(source.unit),
    decimals: null,
    valid_min: null,
    valid_max: null,
  };
  return { defs: [...state.defs, def], mapping: { ...state.mapping, [source.source]: def.key } };
}

export function updateDef(state: MappingState, key: string, patch: Partial<Pick<NewMeetpuntDef, "name" | "group">>): MappingState {
  return { ...state, defs: state.defs.map((d) => (d.key === key ? { ...d, ...patch } : d)) };
}

/** Defs that at least one source points at. */
export function usedDefs(state: MappingState): NewMeetpuntDef[] {
  const used = new Set(Object.values(state.mapping));
  return state.defs.filter((d) => used.has(d.key));
}

/** Body for `POST api/import/preview` and `/start` (without `file`). */
export function payload(state: MappingState): { mapping: ImportMapping; new_meetpunten: NewMeetpuntDef[] } {
  return { mapping: { ...state.mapping }, new_meetpunten: usedDefs(state) };
}

const label = (s: ImportSource): string => s.friendly_name ?? s.source;

/**
 * Row order: mapped sources first, grouped by meetpunt (by name) and then by first point;
 * skipped sources after them, by name.
 */
export function sortSources(
  sources: readonly ImportSource[],
  mapping: ImportMapping,
  nameOf: (key: string) => string,
): ImportSource[] {
  return [...sources].sort((a, b) => {
    const ka = mapping[a.source] ?? null;
    const kb = mapping[b.source] ?? null;
    if ((ka === null) !== (kb === null)) return ka === null ? 1 : -1;
    if (ka !== null && kb !== null && ka !== kb) {
      return nameOf(ka).localeCompare(nameOf(kb), "nl") || ka.localeCompare(kb);
    }
    if (ka !== null) return a.first - b.first || a.source.localeCompare(b.source);
    return label(a).localeCompare(label(b), "nl") || a.source.localeCompare(b.source);
  });
}

/** Free-text filter on friendly name, source id and meetpunt name. */
export function matchesFilter(s: ImportSource, text: string, targetName: string | null): boolean {
  const q = text.trim().toLowerCase();
  if (q === "") return true;
  return [s.friendly_name ?? "", s.source, targetName ?? ""].some((t) => t.toLowerCase().includes(q));
}
