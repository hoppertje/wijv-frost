import { useEffect, useMemo, useRef, useState } from "preact/hooks";

import {
  fetchImportFiles,
  fetchImportPreview,
  influxResult,
  type ImportFiles,
  type ImportPreview,
  ImportRequestError,
  type ImportResult,
  type ImportStatus,
  type MeetpuntConfig,
  postImportPreview,
  startImport,
  startImportScan,
} from "../api";
import { formatDate, formatDateTime, formatNumber } from "../format";
import { type ExistingMeetpunt, type MappingState, payload, usedDefs } from "../importmapping";
import { nl } from "../strings";
import { ImportMappingTable, problemText } from "./ImportMappingTable";

const PREVIEW_DEBOUNCE_MS = 400;

interface Props {
  /** The shared job status (InfluxDB and HA history jobs use one job slot). */
  status: ImportStatus | null;
  /** A job was started: its first status. */
  onStatus: (status: ImportStatus) => void;
  meetpunten: ReadonlyMap<string, MeetpuntConfig>;
  timeZone: string;
  /** An import finished: meetpunten may have been created. */
  onImported: () => void;
}

export const isBusy = (s: ImportStatus | null): boolean =>
  s !== null && (s.state === "scanning" || s.state === "checking" || s.state === "importing");
const isInfluxJob = (s: ImportStatus | null): boolean => s !== null && (s.job === "scan" || s.job === "import");
const mb = (bytes: number): string => formatNumber(bytes / 1_000_000, bytes < 10_000_000 ? 1 : 0);

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

/** InfluxDB import on the Status page (spec §3.7, §6.5): file, scan, mapping, start, progress, result. */
export function ImportSection({ status, onStatus, meetpunten, timeZone, onImported }: Props) {
  const [files, setFiles] = useState<ImportFiles | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [mstate, setMstate] = useState<MappingState | null>(null);
  const [edits, setEdits] = useState(0);
  const [orderKey, setOrderKey] = useState(0);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [requestError, setRequestError] = useState<ImportRequestError | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [starting, setStarting] = useState(false);
  const previewSeq = useRef(0);
  const prevBusy = useRef(isBusy(status));

  const existing: ExistingMeetpunt[] = useMemo(
    () => [...meetpunten.values()].map((m) => ({ key: m.key, name: m.name, unit: m.unit, group: m.group })),
    [meetpunten],
  );
  const busy = isBusy(status);

  const loadFiles = (): void => {
    fetchImportFiles()
      .then((f) => {
        setFiles(f);
        setSelected((cur) => {
          if (cur !== null && f.files.some((x) => x.name === cur)) return cur;
          return (f.files.find((x) => x.scanned) ?? f.files[0])?.name ?? null;
        });
      })
      .catch((err: unknown) => {
        setRequestError(new ImportRequestError(0, "files", errorText(err)));
      });
  };

  /** GET the preview: the mapping pre-filled from mapping.json (discards local edits). */
  const loadPreview = (): void => {
    const seq = ++previewSeq.current;
    fetchImportPreview()
      .then((p) => {
        if (seq !== previewSeq.current) return;
        setPreview(p);
        setMstate(p === null ? null : { mapping: { ...p.mapping }, defs: p.new_meetpunten });
        setPreviewError(null);
        setOrderKey((k) => k + 1);
      })
      .catch((err: unknown) => {
        if (seq === previewSeq.current) setPreviewError(errorText(err));
      });
  };

  // Initial load.
  useEffect(() => {
    loadFiles();
    loadPreview();
  }, []);

  // Reload files and preview when a job ends (the status page polls while one runs).
  useEffect(() => {
    if (busy) {
      prevBusy.current = true;
    } else if (prevBusy.current && status !== null) {
      prevBusy.current = false;
      loadFiles();
      loadPreview();
      if (status.job === "import") onImported();
    }
  }, [status]);

  // Debounced live check of an edited mapping.
  useEffect(() => {
    if (edits === 0 || mstate === null) return undefined;
    if (usedDefs(mstate).some((d) => d.name.trim() === "")) return undefined;
    const t = setTimeout(() => {
      const seq = ++previewSeq.current;
      const body = payload(mstate);
      postImportPreview(body.mapping, body.new_meetpunten)
        .then((p) => {
          if (seq !== previewSeq.current) return;
          setPreview(p);
          setPreviewError(null);
        })
        .catch((err: unknown) => {
          if (seq === previewSeq.current) setPreviewError(errorText(err));
        });
    }, PREVIEW_DEBOUNCE_MS);
    return () => {
      clearTimeout(t);
    };
  }, [edits]);

  const editMapping = (next: MappingState): void => {
    setMstate(next);
    setEdits((n) => n + 1);
  };

  const scan = (): void => {
    if (selected === null) return;
    setRequestError(null);
    startImportScan(selected)
      .then((s) => {
        prevBusy.current = true;
        onStatus(s);
      })
      .catch((err: unknown) => {
        setRequestError(err instanceof ImportRequestError ? err : new ImportRequestError(0, "scan", errorText(err)));
      });
  };

  const start = (): void => {
    if (selected === null || mstate === null) return;
    const body = payload(mstate);
    setStarting(true);
    setRequestError(null);
    startImport(selected, body.mapping, body.new_meetpunten)
      .then((s) => {
        prevBusy.current = true;
        onStatus(s);
      })
      .catch((err: unknown) => {
        const e = err instanceof ImportRequestError ? err : new ImportRequestError(0, "start", errorText(err));
        setRequestError(e);
        if (e.problems.length > 0 && preview !== null) setPreview({ ...preview, problems: e.problems });
      })
      .finally(() => {
        setStarting(false);
        setConfirming(false);
      });
  };

  const fileInfo = files?.files.find((f) => f.name === selected);
  const showMapping =
    !busy && preview !== null && mstate !== null && fileInfo?.scanned === true && preview.file === selected;
  const nameOf = (key: string): string =>
    meetpunten.get(key)?.name ?? mstate?.defs.find((d) => d.key === key)?.name ?? key;
  const targets = preview !== null ? Object.values(preview.targets) : [];
  const mappedCount = mstate !== null ? Object.values(mstate.mapping).filter((k) => k !== null).length : 0;
  const emptyName = mstate !== null && usedDefs(mstate).some((d) => d.name.trim() === "");
  const canStart =
    showMapping && !starting && targets.length > 0 && preview.problems.length === 0 && !emptyName && previewError === null;

  return (
    <section class="import-section">
      <h3>{nl.importTitle}</h3>
      <p class="note">{nl.importIntro}</p>

      {files !== null &&
        (files.files.length === 0 ? (
          <p class="warn">{nl.importNoFiles(files.dir)}</p>
        ) : (
          <div class="row">
            <label class="field grow">
              <span>{nl.importFilesLabel}</span>
              <select
                value={selected ?? ""}
                disabled={busy}
                onChange={(e) => {
                  setSelected(e.currentTarget.value);
                }}
              >
                {files.files.map((f) => (
                  <option key={f.name} value={f.name}>
                    {nl.importFileOption(f.name, mb(f.size), formatDate(f.mtime, timeZone), f.scanned)}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" disabled={busy || selected === null} onClick={scan}>
              {fileInfo?.scanned === true ? nl.importRescan : nl.importScan}
            </button>
            {showMapping && (
              <button type="button" title={nl.importReloadMappingHint} onClick={loadPreview}>
                {nl.importReloadMapping}
              </button>
            )}
          </div>
        ))}
      {files !== null && files.files.length > 0 && (
        <p class="note">
          {nl.importDirHint(files.dir)} · {files.mapping_file ? nl.importMappingFile : nl.importNoMappingFile}
        </p>
      )}

      {requestError !== null && (
        <div class="errors" role="alert">
          {requestError.message}
          {requestError.problems.length > 0 && (
            <ul class="error-list">
              {requestError.problems.map((p, i) => (
                <li key={i}>{problemText(p, nameOf)}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      {busy && !isInfluxJob(status) && <p class="note">{nl.jobOtherBusy}</p>}
      {status !== null && busy && isInfluxJob(status) && (
        <div class="import-progress">
          <p>{status.state === "scanning" ? nl.importScanning(status.file ?? "") : nl.importImporting(status.file ?? "")}</p>
          <progress value={status.progress ?? 0} max={1} />
          <span class="note">
            {" "}
            {formatNumber((status.progress ?? 0) * 100, 0)}% · {nl.importBytes(mb(status.bytes_read), mb(status.bytes_total))}
          </span>
          <p class="note">{nl.importBusyNote}</p>
        </div>
      )}

      {status !== null && isInfluxJob(status) && status.state === "error" && status.message !== null && (
        <div class="errors" role="alert">
          <strong>{nl.importFailed}:</strong> {status.message}
        </div>
      )}

      {!busy && status?.scan != null && status.scan.file === selected && (
        <p class="note">
          {nl.importScanSummary(
            status.scan.file,
            formatDateTime(status.scan.scanned_at, timeZone),
            formatNumber(status.scan.lines, 0),
            status.scan.sources,
            formatNumber(status.scan.unparseable, 0),
          )}
        </p>
      )}
      {!busy && fileInfo !== undefined && !fileInfo.scanned && <p class="note">{nl.importScanFirst}</p>}

      {showMapping && (
        <>
          <ImportMappingTable
            preview={preview}
            state={mstate}
            onChange={editMapping}
            existing={existing}
            timeZone={timeZone}
            orderKey={orderKey}
            disabled={starting}
          />
          {previewError !== null && (
            <div class="errors">
              {nl.importPreviewFailed} {previewError}
            </div>
          )}
          {preview.problems.length > 0 && (
            <div class="errors">
              {nl.importProblemsTitle}
              <ul class="error-list">
                {preview.problems.map((p, i) => (
                  <li key={i}>{problemText(p, nameOf)}</li>
                ))}
              </ul>
            </div>
          )}
          <div class="row-buttons">
            <button
              type="button"
              class="primary"
              disabled={!canStart}
              onClick={() => {
                setConfirming(true);
              }}
            >
              {nl.importStart}
            </button>
            <span class="note">
              {nl.importSummary(mappedCount, targets.length, targets.filter((t) => t.new).length)}
            </span>
          </div>
        </>
      )}

      {status !== null && influxResult(status) !== null && !busy && (
        <ImportResultView
          result={influxResult(status) as ImportResult}
          status={status}
          nameOf={nameOf}
          timeZone={timeZone}
        />
      )}

      {confirming && (
        <div class="modal-back" role="presentation">
          <div class="modal" role="alertdialog" aria-modal="true" aria-labelledby="import-confirm-title">
            <h2 id="import-confirm-title">{nl.importConfirmTitle}</h2>
            <p>{nl.importSummary(mappedCount, targets.length, targets.filter((t) => t.new).length)}</p>
            <p>{nl.importConfirmText}</p>
            <div class="row-buttons">
              <button type="button" class="primary" disabled={starting} onClick={start}>
                {nl.importConfirmStart}
              </button>
              <button
                type="button"
                onClick={() => {
                  setConfirming(false);
                }}
              >
                {nl.cancel}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

interface ResultProps {
  result: ImportResult;
  status: ImportStatus;
  nameOf: (key: string) => string;
  timeZone: string;
}

/** The last import result (spec §3.7 step 4). */
function ImportResultView({ result, status, nameOf, timeZone }: ResultProps) {
  const n = (v: number): string => formatNumber(v, 0);
  const skipped = Object.entries(result.skipped) as [keyof ImportResult["skipped"], number | undefined][];
  // After a later scan, status.file/finished_at describe the scan, not this import.
  const own = status.job === "import";
  return (
    <div class="import-result">
      <h4>{nl.importResultTitle}</h4>
      {own && status.finished_at !== null && (
        <p>
          {nl.importResultWhen(
            status.file ?? "",
            formatDateTime(status.finished_at, timeZone),
            nl.importDuration(result.duration),
          )}
        </p>
      )}
      <p>{nl.importResultTotal(n(result.imported), n(result.lines), n(result.unparseable))}</p>
      {result.replaced !== undefined && result.replaced > 0 && <p>{nl.importResultReplaced(n(result.replaced))}</p>}
      <table class="status-table import-skipped">
        <caption>{nl.importSkippedTitle}</caption>
        <tbody>
          {skipped.map(([k, v]) => (
            <tr key={k}>
              <th>{nl.importSkipped[k]}</th>
              <td class="num">{v === undefined ? "–" : n(v)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <table class="sensor-table">
        <thead>
          <tr>
            <th>{nl.importColMeetpunt}</th>
            <th class="num">{nl.importColImported}</th>
            <th class="num">{nl.importColRows}</th>
            <th class="num">{nl.importSkipped.out_of_range}</th>
            <th class="num">{nl.importSkipped.after_live}</th>
            <th class="num">{nl.importSkipped.overlap}</th>
            <th class="num">{nl.importSkipped.unit_mismatch}</th>
            <th class="num">{nl.importSkipped.existing}</th>
            <th class="num">{nl.importColReplaced}</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(result.meetpunten).map(([key, m]) => (
            <tr key={key}>
              <td>
                {nameOf(key)} {m.created && <span class="badge badge-ok">{nl.importCreated}</span>}
              </td>
              <td class="num">{n(m.imported)}</td>
              <td class="num">{n(m.rows)}</td>
              <td class="num">{n(m.out_of_range)}</td>
              <td class="num">{n(m.after_live)}</td>
              <td class="num">{n(m.overlap)}</td>
              <td class="num">{n(m.unit_mismatch)}</td>
              <td class="num">{m.existing === undefined ? "–" : n(m.existing)}</td>
              <td class="num">{m.replaced === undefined ? "–" : n(m.replaced)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
