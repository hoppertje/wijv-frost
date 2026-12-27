/** Calls to the add-on REST API. URLs are relative so they work below the Ingress path. */

export interface Status {
  status: string;
  version: string;
  time_zone?: string | null;
  message?: string;
  ha_connected?: boolean;
  collecting?: boolean;
  last_commit?: number | null;
  buffer_size?: number;
  paused?: boolean;
  db_size?: number;
  ignored?: Record<string, number>;
  config_errors?: Record<string, string[]>;
  rollup_lag?: number | null;
  /** The `/api/import/status` body. */
  import?: ImportStatus;
}

export class ApiError extends Error {}

function isStatus(value: unknown): value is Status {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const v = value as Record<string, unknown>;
  return typeof v.status === "string" && typeof v.version === "string";
}

async function getJson(url: string, fetchFn: typeof fetch, signal?: AbortSignal): Promise<unknown> {
  const init: RequestInit = { headers: { Accept: "application/json" } };
  if (signal !== undefined) init.signal = signal;
  const response = await fetchFn(url, init);
  if (!response.ok) {
    let message = `GET ${url} failed with HTTP ${String(response.status)}`;
    try {
      const body = (await response.json()) as { message?: unknown };
      if (typeof body.message === "string") message = body.message;
    } catch {
      // Not a JSON error body; keep the generic message.
    }
    throw new ApiError(message);
  }
  return response.json();
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

export async function fetchStatus(fetchFn: typeof fetch = fetch): Promise<Status> {
  const body = await getJson("api/status", fetchFn);
  if (!isStatus(body)) {
    throw new ApiError("GET api/status returned an unexpected body");
  }
  return body;
}

// ------------------------------------------------------------------ config files (spec §3.6)

export interface PanelSensor {
  key: string;
  color: string | null;
}

export interface ReferenceLine {
  value: number;
  label: string;
  color: string | null;
}

export interface LinePanelConfig {
  id: string;
  type: "line";
  title: string;
  width: Width;
  sensors: PanelSensor[];
  y_soft_min: number | null;
  y_soft_max: number | null;
  reference_lines: ReferenceLine[];
  show_band: boolean;
}

export interface StatPanelConfig {
  id: string;
  type: "stat";
  title: string;
  width: Width;
  sensor: string;
  show_range_min_max: boolean;
}

export type Width = "full" | "half" | "third";
export type PanelConfig = LinePanelConfig | StatPanelConfig;

export interface DashboardConfig {
  id: string;
  name: string;
  panels: PanelConfig[];
}

export interface DashboardsFile {
  version: 1;
  default: string | null;
  dashboards: DashboardConfig[];
}

export interface SettingsFile {
  version: 1;
  seasons: { name: string; start: string; end: string }[];
  presets: UnitPresets[];
}

/** Deadband, min interval and bands: one detail level, or a custom meetpunt (spec §3.6). */
export interface SaveRules {
  deadband: number;
  min_interval: number;
  bands: Band[];
}

export type DetailLevel = "high" | "normal" | "low";
export type Detail = DetailLevel | "custom";

/** The three detail levels for one unit; `unit: null` covers all other units. */
export interface UnitPresets {
  unit: string | null;
  high: SaveRules;
  normal: SaveRules;
  low: SaveRules;
}

export interface EntityPeriod {
  entity_id: string;
  from: string;
  to: string | null;
  /** `ha_*`: filled from Home Assistant's history at that detail level (spec §3.8). */
  source: "live" | "import" | "ha_states" | "ha_5min" | "ha_hour";
}

export interface Band {
  from: number;
  to: number;
  deadband: number;
  min_interval: number;
}

export interface MeetpuntConfig {
  key: string;
  name: string;
  group: string | null;
  entities: EntityPeriod[];
  unit: string | null;
  decimals: number;
  enabled: boolean;
  detail: Detail;
  /** Only with `detail: "custom"`; otherwise the preset applies (see presets.ts). */
  deadband?: number;
  min_interval?: number;
  max_interval: number;
  stale_timeout: number | null;
  valid_min: number | null;
  valid_max: number | null;
  bands?: Band[];
}

export type HealthState = "ok" | "not_found" | "unavailable" | "stale" | "unlinked" | "disabled" | "retired";

export interface Health {
  state: HealthState;
  since: number | null;
}

export interface MeetpuntenFile {
  version: 1;
  meetpunten: MeetpuntConfig[];
}

export interface ConfigResponse<T> {
  hash: string;
  config: T;
  errors: unknown[];
}

export interface MeetpuntenResponse extends ConfigResponse<MeetpuntenFile> {
  has_data: Record<string, boolean>;
  health: Record<string, Health>;
}

async function fetchConfig<T>(name: string, fetchFn: typeof fetch): Promise<ConfigResponse<T>> {
  const body = await getJson(`api/${name}`, fetchFn);
  if (!isObject(body) || !isObject(body.config) || typeof body.hash !== "string") {
    throw new ApiError(`GET api/${name} returned an unexpected body`);
  }
  // The backend validates the file with pydantic before serving it.
  return body as unknown as ConfigResponse<T>;
}

export const fetchDashboards = (f: typeof fetch = fetch) =>
  fetchConfig<DashboardsFile>("dashboards", f);
export interface SettingsResponse extends ConfigResponse<SettingsFile> {
  /** The built-in presets (spec §5.2). */
  default_presets: UnitPresets[];
}

export const fetchSettings = async (f: typeof fetch = fetch): Promise<SettingsResponse> => {
  const body = await fetchConfig<SettingsFile>("settings", f);
  // GET api/settings always adds default_presets.
  return body as SettingsResponse;
};
export const fetchMeetpunten = async (f: typeof fetch = fetch): Promise<MeetpuntenResponse> => {
  const body = await fetchConfig<MeetpuntenFile>("meetpunten", f);
  // GET api/meetpunten always adds has_data and health (spec §5.2).
  return body as MeetpuntenResponse;
};

// ------------------------------------------------------------------ saving (spec §3.6 conflict rules)

/** A refused save: 409 conflict (offer to reload) or 422 validation errors. */
export class SaveError extends Error {
  constructor(
    readonly kind: "conflict" | "invalid" | "other",
    message: string,
    readonly errors: string[] = [],
  ) {
    super(message);
  }
}

async function send(method: "PUT" | "POST", url: string, body: unknown, fetchFn: typeof fetch): Promise<unknown> {
  let response: Response;
  try {
    response = await fetchFn(url, {
      method,
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body),
    });
  } catch (err) {
    throw new SaveError("other", err instanceof Error ? err.message : String(err));
  }
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    // Empty or non-JSON body; handled below.
  }
  if (response.ok) return data;
  const obj = isObject(data) ? data : {};
  const message =
    typeof obj.message === "string" ? obj.message : `${method} ${url}: HTTP ${String(response.status)}`;
  const errors = Array.isArray(obj.errors) ? obj.errors.map((e) => String(e)) : [];
  const kind = response.status === 409 ? "conflict" : response.status === 422 ? "invalid" : "other";
  throw new SaveError(kind, message, errors);
}

function hashOf(data: unknown): string {
  if (!isObject(data) || typeof data.hash !== "string") throw new SaveError("other", "Unexpected response");
  return data.hash;
}

export async function saveConfig(
  name: "meetpunten" | "dashboards" | "settings",
  baseHash: string,
  config: unknown,
  fetchFn: typeof fetch = fetch,
): Promise<string> {
  return hashOf(await send("PUT", `api/${name}`, { base_hash: baseHash, config }, fetchFn));
}

export async function replaceSensor(
  key: string,
  baseHash: string,
  entityId: string,
  fetchFn: typeof fetch = fetch,
): Promise<string> {
  const url = `api/meetpunten/${encodeURIComponent(key)}/replace`;
  return hashOf(await send("POST", url, { base_hash: baseHash, entity_id: entityId }, fetchFn));
}

/** "Buiten gebruik zetten": close the current link now and disable (spec §6.4). */
export async function retireMeetpunt(key: string, baseHash: string, fetchFn: typeof fetch = fetch): Promise<string> {
  const url = `api/meetpunten/${encodeURIComponent(key)}/retire`;
  return hashOf(await send("POST", url, { base_hash: baseHash }, fetchFn));
}

export async function addMeetpunt(
  baseHash: string,
  entityId: string,
  name: string,
  group: string | null,
  fetchFn: typeof fetch = fetch,
): Promise<string> {
  const body = { base_hash: baseHash, entity_id: entityId, name, group };
  return hashOf(await send("POST", "api/meetpunten/add", body, fetchFn));
}

// ------------------------------------------------------------------ HA entities (spec §5.2)

export interface HaEntity {
  entity_id: string;
  name: string;
  unit: string | null;
  device_class: string | null;
  state: string;
  created_at: number | null;
  linked_to: string | null;
}

export async function fetchEntities(unit?: string | null, fetchFn: typeof fetch = fetch): Promise<HaEntity[]> {
  const qs = unit ? `?${new URLSearchParams({ unit }).toString()}` : "";
  const body = await getJson(`api/entities${qs}`, fetchFn);
  if (!Array.isArray(body)) throw new ApiError("GET api/entities returned an unexpected body");
  return body as HaEntity[];
}

// ------------------------------------------------------------------ data (spec §5.3)

export type RawPoint = [number, number | null];
export type BucketPoint = [number, number | null, number | null, number | null];

export interface Series {
  key: string;
  name: string;
  unit: string | null;
  decimals: number;
  points: (RawPoint | BucketPoint)[];
}

export interface SeriesResponse {
  resolution: "raw" | "bucket";
  bucket: number | null;
  series: Series[];
}

export async function fetchSeries(
  sensors: readonly string[],
  from: number,
  to: number,
  signal?: AbortSignal,
  fetchFn: typeof fetch = fetch,
): Promise<SeriesResponse> {
  const qs = new URLSearchParams({
    sensors: sensors.join(","),
    from: String(Math.floor(from)),
    to: String(Math.ceil(to)),
  });
  const body = await getJson(`api/series?${qs.toString()}`, fetchFn, signal);
  if (!isObject(body) || !Array.isArray(body.series)) {
    throw new ApiError("GET api/series returned an unexpected body");
  }
  return body as unknown as SeriesResponse;
}

export interface Current {
  key: string;
  value: number | null;
  ts: number | null;
  state: "ok" | "unavailable" | "stale";
}

export async function fetchCurrent(
  sensors: readonly string[],
  fetchFn: typeof fetch = fetch,
): Promise<Current[]> {
  const qs = new URLSearchParams({ sensors: sensors.join(",") });
  const body = await getJson(`api/current?${qs.toString()}`, fetchFn);
  if (!Array.isArray(body)) {
    throw new ApiError("GET api/current returned an unexpected body");
  }
  return body as Current[];
}

// ------------------------------------------------------------------ InfluxDB import (spec §3.7, §5.2)

export interface ImportFileInfo {
  name: string;
  size: number;
  mtime: number;
  scanned: boolean;
}

export interface ImportFiles {
  dir: string;
  files: ImportFileInfo[];
  mapping_file: boolean;
}

export interface ImportScanSummary {
  file: string;
  size: number;
  scanned_at: number;
  duration: number;
  lines: number;
  sources: number;
  unparseable: number;
  non_numeric: number;
}

export interface ImportCounts {
  imported: number;
  out_of_range: number;
  after_live: number;
  overlap: number;
  unit_mismatch: number;
  /** Covered by HA states data (§3.8); absent in results saved before detail levels. */
  existing?: number;
  /** Lower-level HA samples replaced. */
  replaced?: number;
}

export interface ImportMeetpuntResult extends ImportCounts {
  rows: number;
  created: boolean;
  sources: string[];
}

export interface ImportResult {
  duration: number;
  lines: number;
  unparseable: number;
  imported: number;
  /** Lower-level HA samples replaced; absent in results saved before detail levels. */
  replaced?: number;
  skipped: {
    out_of_range: number;
    after_live: number;
    overlap: number;
    unit_mismatch: number;
    existing?: number;
    non_numeric: number;
    unmapped: number;
  };
  meetpunten: Record<string, ImportMeetpuntResult>;
}

export type ImportState = "idle" | "scanning" | "checking" | "importing" | "done" | "error";
export type ImportJob = "scan" | "import" | "ha_check" | "ha_import";

export interface ImportStatus {
  state: ImportState;
  job: ImportJob | null;
  file: string | null;
  progress: number | null;
  bytes_read: number;
  bytes_total: number;
  /** HA history jobs: meetpunten processed of `total`, and the one in progress. */
  done: number;
  total: number;
  current: string | null;
  started_at: number | null;
  finished_at: number | null;
  message: string | null;
  scan: ImportScanSummary | null;
  /** The InfluxDB import result (job scan/import) or the HA history result (ha_*). */
  result: ImportResult | HaHistoryResult | null;
}

/** The InfluxDB import result in a status, or null when the last job was an HA one. */
export function influxResult(status: ImportStatus): ImportResult | null {
  return status.job === "scan" || status.job === "import" ? (status.result as ImportResult | null) : null;
}

/** The HA history result in a status, or null when the last job was an InfluxDB one. */
export function haHistoryResult(status: ImportStatus): HaHistoryResult | null {
  return status.job === "ha_check" || status.job === "ha_import" ? (status.result as HaHistoryResult | null) : null;
}

// ---------------------------------------------------------------- HA history (spec §3.8)

export type HaSource = "ha_states" | "ha_5min" | "ha_hour";

export interface HaHistoryRequest {
  from: number | null;
  to: number | null;
  keys: string[] | null;
}

export interface HaHistoryWrite {
  source: HaSource;
  entity_id: string;
  points: number;
  end_markers: number;
  /** The span this entity's data decides (outages included); `to` exclusive. */
  from: number;
  to: number;
  /** Lower-level samples that are (or would be) replaced. */
  replaced: number;
}

export interface HaHistoryProblem {
  code: "no_entities" | "no_data" | "unit_mismatch";
  entity_id?: string;
  source?: HaSource;
  unit?: string | null;
}

export interface HaHistorySkipped {
  out_of_range: number;
  no_mean: number;
  unit_mismatch: number;
}

export interface HaHistoryMeetpunt {
  name: string;
  /** Seconds of the request period already covered, per detail level. */
  present: { full: number; "5min": number; hour: number };
  writes: HaHistoryWrite[];
  skipped: HaHistorySkipped;
  problems: HaHistoryProblem[];
}

export interface HaHistoryResult {
  request: HaHistoryRequest;
  finished_at: number;
  duration: number;
  totals: { points: number; end_markers: number; replaced: number } & HaHistorySkipped;
  meetpunten: Record<string, HaHistoryMeetpunt>;
}

/** A meetpunt to create (`NewMeetpuntDef` in the backend). */
export interface NewMeetpuntDef {
  key: string;
  name: string;
  group: string | null;
  /** null: the unit of its earliest source. */
  unit: string | null;
  decimals: number | null;
  valid_min: number | null;
  valid_max: number | null;
}

export interface ImportSource {
  source: string;
  friendly_name: string | null;
  unit: string | null;
  count: number;
  first: number;
  last: number;
  non_numeric: number;
  mapping: string | null;
  suggested: { name: string; key: string };
}

export interface ImportTarget {
  unit: string | null;
  decimals: number;
  valid_min: number | null;
  valid_max: number | null;
  live_from: number | null;
  new: boolean;
  sources: string[];
}

export interface ImportOverlap {
  key: string;
  earlier: string;
  later: string;
  from: number;
  to: number;
}

export interface ImportProblem {
  code: string;
  source?: string;
  key?: string;
  source_unit?: string | null;
  meetpunt_unit?: string | null;
  decimals?: number;
  stored?: number;
}

export type ImportMapping = Record<string, string | null>;

export interface ImportPreview {
  file: string;
  size: number;
  scanned_at: number;
  lines: number;
  unparseable: number;
  non_numeric: number;
  sources: ImportSource[];
  mapping: ImportMapping;
  new_meetpunten: NewMeetpuntDef[];
  targets: Record<string, ImportTarget>;
  overlaps: ImportOverlap[];
  problems: ImportProblem[];
  mapping_file: { present: boolean; errors: string[]; unknown_sources: string[] };
}

/** A refused import request: HTTP status, error code, Dutch message, blocking problems. */
export class ImportRequestError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly problems: ImportProblem[] = [],
  ) {
    super(message);
  }
}

async function importCall(url: string, body: unknown, fetchFn: typeof fetch): Promise<unknown> {
  const init: RequestInit = { headers: { Accept: "application/json" } };
  if (body !== undefined) {
    init.method = "POST";
    init.headers = { "Content-Type": "application/json", Accept: "application/json" };
    init.body = JSON.stringify(body);
  }
  let response: Response;
  try {
    response = await fetchFn(url, init);
  } catch (err) {
    throw new ImportRequestError(0, "network", err instanceof Error ? err.message : String(err));
  }
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    // Empty or non-JSON body; handled below.
  }
  if (response.ok) return data;
  const obj = isObject(data) ? data : {};
  const code = typeof obj.error === "string" ? obj.error : "http";
  const message = typeof obj.message === "string" ? obj.message : `${url}: HTTP ${String(response.status)}`;
  const problems = Array.isArray(obj.problems) ? (obj.problems as ImportProblem[]) : [];
  throw new ImportRequestError(response.status, code, message, problems);
}

// The bodies below are built by the backend importer; only their outer shape is checked.

export async function fetchImportFiles(fetchFn: typeof fetch = fetch): Promise<ImportFiles> {
  const body = await importCall("api/import/files", undefined, fetchFn);
  if (!isObject(body) || !Array.isArray(body.files)) throw new ApiError("GET api/import/files: unexpected body");
  return body as unknown as ImportFiles;
}

export async function fetchImportStatus(fetchFn: typeof fetch = fetch): Promise<ImportStatus> {
  const body = await importCall("api/import/status", undefined, fetchFn);
  if (!isObject(body) || typeof body.state !== "string") throw new ApiError("GET api/import/status: unexpected body");
  return body as unknown as ImportStatus;
}

/** The pre-filled preview, or null when there is no current scan (409 `scan_required`). */
export async function fetchImportPreview(fetchFn: typeof fetch = fetch): Promise<ImportPreview | null> {
  try {
    return (await importCall("api/import/preview", undefined, fetchFn)) as ImportPreview;
  } catch (err) {
    if (err instanceof ImportRequestError && err.code === "scan_required") return null;
    throw err;
  }
}

/** The last check, or null when there is none (409 `check_required`). */
export async function fetchHaHistoryCheck(fetchFn: typeof fetch = fetch): Promise<HaHistoryResult | null> {
  try {
    return (await importCall("api/ha-history/check", undefined, fetchFn)) as HaHistoryResult;
  } catch (err) {
    if (err instanceof ImportRequestError && err.code === "check_required") return null;
    throw err;
  }
}

export async function startHaHistoryCheck(
  request: HaHistoryRequest,
  fetchFn: typeof fetch = fetch,
): Promise<ImportStatus> {
  return (await importCall("api/ha-history/check", request, fetchFn)) as ImportStatus;
}

export async function startHaHistoryImport(
  request: HaHistoryRequest,
  fetchFn: typeof fetch = fetch,
): Promise<ImportStatus> {
  return (await importCall("api/ha-history/start", request, fetchFn)) as ImportStatus;
}

export async function postImportPreview(
  mapping: ImportMapping,
  newMeetpunten: NewMeetpuntDef[],
  fetchFn: typeof fetch = fetch,
): Promise<ImportPreview> {
  const body = { mapping, new_meetpunten: newMeetpunten };
  return (await importCall("api/import/preview", body, fetchFn)) as ImportPreview;
}

export async function startImportScan(file: string, fetchFn: typeof fetch = fetch): Promise<ImportStatus> {
  return (await importCall("api/import/scan", { file }, fetchFn)) as ImportStatus;
}

export async function startImport(
  file: string,
  mapping: ImportMapping,
  newMeetpunten: NewMeetpuntDef[],
  fetchFn: typeof fetch = fetch,
): Promise<ImportStatus> {
  const body = { file, mapping, new_meetpunten: newMeetpunten };
  return (await importCall("api/import/start", body, fetchFn)) as ImportStatus;
}
