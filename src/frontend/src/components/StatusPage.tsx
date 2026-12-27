import { useEffect, useState } from "preact/hooks";

import { fetchImportStatus, type ImportStatus, type MeetpuntConfig, type Status } from "../api";
import { formatDateTime, formatNumber } from "../format";
import { nl } from "../strings";
import { VERSION } from "../version";
import { HaHistorySection } from "./HaHistorySection";
import { ImportSection, isBusy } from "./ImportSection";

const POLL_MS = 1500;

interface Props {
  status: Status;
  meetpunten: ReadonlyMap<string, MeetpuntConfig>;
  timeZone: string;
  /** An import finished; reload the config (new meetpunten). */
  onImported: () => void;
}

/** Status page (spec §6.5): every field of `GET /api/status`. */
export function StatusPage({ status, meetpunten, timeZone, onImported }: Props) {
  // One job status for both import sections: they share the importer's job slot.
  const [job, setJob] = useState<ImportStatus | null>(status.import ?? null);
  const refreshJob = (): void => {
    fetchImportStatus()
      .then(setJob)
      .catch(() => {
        // Keep the last known status; the next poll tries again.
      });
  };
  useEffect(refreshJob, []);
  useEffect(() => {
    if (!isBusy(job)) return undefined;
    const t = setTimeout(refreshJob, POLL_MS);
    return () => {
      clearTimeout(t);
    };
  }, [job]);
  const ignored = Object.entries(status.ignored ?? {});
  const errors = Object.entries(status.config_errors ?? {});
  const rows: [string, string][] = [
    [nl.statusOverall, status.status],
    [nl.statusMessage, status.message ?? ""],
    [nl.haConnection, status.ha_connected === true ? nl.connected : nl.disconnected],
    [nl.collecting, status.collecting === false ? nl.collectingOff : nl.yes],
    [nl.lastCommit, status.last_commit != null ? formatDateTime(status.last_commit, timeZone) : nl.never],
    [nl.bufferSize, String(status.buffer_size ?? 0)],
    [nl.paused, status.paused === true ? nl.yes : nl.no],
    [nl.dbSize, nl.megabytes(formatNumber((status.db_size ?? 0) / 1_000_000, 1))],
    [nl.rollupLag, status.rollup_lag != null ? nl.seconds(status.rollup_lag) : "–"],
    [nl.timeZoneLabel, status.time_zone ?? "–"],
    [nl.versionBackend, status.version],
    [nl.versionFrontend, VERSION],
  ];
  return (
    <div class="page-wide">
      <table class="status-table">
        <tbody>
          {rows.map(([label, value]) => (
            <tr key={label}>
              <th>{label}</th>
              <td class={label === nl.statusOverall ? `status-${value}` : ""}>{value}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>{nl.configErrorsLabel}</h3>
      {errors.length === 0 ? (
        <p class="note">{nl.noErrors}</p>
      ) : (
        <ul class="error-list">
          {errors.map(([file, list]) => (
            <li key={file}>
              <strong>{file}.json</strong>
              <ul>
                {list.map((e, i) => (
                  <li key={i}>{e}</li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}

      <h3>{nl.ignoredLabel}</h3>
      {ignored.length === 0 ? (
        <p class="note">{nl.noErrors}</p>
      ) : (
        <table class="status-table">
          <tbody>
            {ignored.map(([key, n]) => (
              <tr key={key}>
                <th>{meetpunten.get(key)?.name ?? key}</th>
                <td>{n}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <ImportSection status={job} onStatus={setJob} meetpunten={meetpunten} timeZone={timeZone} onImported={onImported} />
      <HaHistorySection
        status={job}
        onStatus={setJob}
        meetpunten={meetpunten}
        timeZone={timeZone}
        onImported={onImported}
      />
    </div>
  );
}
