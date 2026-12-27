/** Panel export (spec §5.4, §6.2): CSV download URL, PNG file name, browser download. */
import { ApiError } from "./api";
import { zonedParts } from "./format";

export interface ExportTarget {
  dashboard: string;
  panel: string;
  from: number;
  to: number;
}

/**
 * Relative `api/export.csv` URL. `bucket` is the chart's current resolution: seconds,
 * `"raw"`, or undefined to let the backend choose the grid like `/api/series`.
 */
export function exportCsvUrl(target: ExportTarget, keys: readonly string[], bucket?: number | "raw"): string {
  const params = new URLSearchParams({
    sensors: keys.join(","),
    from: String(Math.floor(target.from)),
    to: String(Math.ceil(target.to)),
    dashboard: target.dashboard,
    panel: target.panel,
  });
  if (bucket !== undefined) params.set("bucket", String(bucket));
  return `api/export.csv?${params.toString()}`;
}

const pad = (n: number, width = 2): string => String(n).padStart(width, "0");

/** Local `yyyymmdd-HHMM`, as in the CSV file name the backend sends. */
export function fileStamp(ts: number, timeZone: string): string {
  const p = zonedParts(Math.floor(ts), timeZone);
  return `${pad(p.year, 4)}${pad(p.month)}${pad(p.day)}-${pad(p.hour)}${pad(p.minute)}`;
}

function slug(text: string): string {
  return text.replace(/[^A-Za-z0-9-]+/g, "_").replace(/^_+|_+$/g, "");
}

/** `wijv_<dashboard>_<panel>_<from>_<to>.<ext>`; empty parts are left out. */
export function exportFileName(target: ExportTarget, timeZone: string, ext: string): string {
  const parts = [
    "wijv",
    slug(target.dashboard),
    slug(target.panel),
    fileStamp(target.from, timeZone),
    fileStamp(target.to, timeZone),
  ];
  return `${parts.filter((p) => p !== "").join("_")}.${ext}`;
}

/** Start a download of `href` (a URL or data URL). */
export function download(href: string, fileName?: string): void {
  const a = document.createElement("a");
  a.href = href;
  if (fileName !== undefined) a.download = fileName;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

/** The file name from a `Content-Disposition: attachment; filename="…"` header. */
export function dispositionFileName(header: string | null): string | undefined {
  const match = header === null ? null : /filename="([^"]+)"/.exec(header);
  return match?.[1];
}

/**
 * Fetch the CSV first, so an error (e.g. too many rows) shows its Dutch message
 * instead of downloading a JSON error body. Rejects with ApiError.
 */
export async function downloadCsv(url: string, fetchFn: typeof fetch = fetch): Promise<void> {
  const response = await fetchFn(url);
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
  const blob = await response.blob();
  const href = URL.createObjectURL(blob);
  download(href, dispositionFileName(response.headers.get("Content-Disposition")) ?? "wijv_export.csv");
  setTimeout(() => {
    URL.revokeObjectURL(href);
  }, 10_000);
}

/** Run a CSV download and report a failure to the user (spec §5.1: Dutch message). */
export function exportCsv(url: string, errorPrefix: string): void {
  downloadCsv(url).catch((err: unknown) => {
    const message = err instanceof Error ? err.message : "";
    window.alert(`${errorPrefix}: ${message}`);
  });
}
