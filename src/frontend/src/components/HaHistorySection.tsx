import { useEffect, useMemo, useRef, useState } from "preact/hooks";

import {
  fetchHaHistoryCheck,
  type HaHistoryMeetpunt,
  type HaHistoryProblem,
  type HaHistoryRequest,
  type HaHistoryResult,
  haHistoryResult,
  ImportRequestError,
  type ImportStatus,
  type MeetpuntConfig,
  startHaHistoryCheck,
  startHaHistoryImport,
} from "../api";
import { groupBy } from "../editing";
import { formatDate, formatDateTime, formatNumber } from "../format";
import { nl } from "../strings";
import { endOfDate, localDate, startOfDate } from "../timerange";
import { isBusy } from "./ImportSection";

interface Props {
  /** The shared job status (InfluxDB and HA history jobs use one job slot). */
  status: ImportStatus | null;
  onStatus: (status: ImportStatus) => void;
  meetpunten: ReadonlyMap<string, MeetpuntConfig>;
  timeZone: string;
  /** An HA import finished: entity periods changed. */
  onImported: () => void;
}

const isHaJob = (s: ImportStatus | null): boolean => s !== null && (s.job === "ha_check" || s.job === "ha_import");
const n = (v: number): string => formatNumber(v, 0);

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

function sameRequest(a: HaHistoryRequest, b: HaHistoryRequest): boolean {
  const keys = (r: HaHistoryRequest): string => (r.keys === null ? "*" : [...r.keys].sort().join("\n"));
  return a.from === b.from && a.to === b.to && keys(a) === keys(b);
}

/** "Historie uit Home Assistant" on the Status page (spec §3.8, §6.5): period, meetpunten, check, import. */
export function HaHistorySection({ status, onStatus, meetpunten, timeZone, onImported }: Props) {
  const all = useMemo(() => [...meetpunten.values()], [meetpunten]);
  const eligible = useMemo(() => all.filter((m) => m.entities.length > 0).map((m) => m.key), [all]);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  /** null: the default, every meetpunt with at least one entity. */
  const [chosen, setChosen] = useState<Set<string> | null>(null);
  const [check, setCheck] = useState<HaHistoryResult | null>(null);
  const [requestError, setRequestError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const busy = isBusy(status);
  const prevBusy = useRef(busy);

  const loadCheck = (): void => {
    fetchHaHistoryCheck()
      .then(setCheck)
      .catch((err: unknown) => {
        setRequestError(errorText(err));
      });
  };

  useEffect(loadCheck, []);

  // Reload the last check when a job ends (the status page polls while one runs).
  useEffect(() => {
    if (busy) {
      prevBusy.current = true;
    } else if (prevBusy.current && status !== null) {
      prevBusy.current = false;
      if (status.job === "ha_check") loadCheck();
      if (status.job === "ha_import") onImported();
    }
  }, [status]);

  const selected = chosen ?? new Set(eligible);
  const fromTs = from === "" ? null : startOfDate(from, timeZone);
  const toTs = to === "" ? null : endOfDate(to, timeZone);
  const badRange = fromTs !== null && toTs !== null && fromTs >= toTs;
  const isDefault = chosen === null || (chosen.size === eligible.length && eligible.every((k) => chosen.has(k)));
  const request: HaHistoryRequest = {
    from: fromTs,
    to: toTs,
    keys: isDefault ? null : [...selected].sort(),
  };
  const canCheck = !busy && !badRange && selected.size > 0;
  const checkMatches = check !== null && sameRequest(check.request, request);
  const canImport = canCheck && checkMatches;

  const toggle = (keys: readonly string[], on: boolean): void => {
    const next = new Set(selected);
    for (const k of keys) {
      if (on) next.add(k);
      else next.delete(k);
    }
    setChosen(next);
  };

  const run = (start: (r: HaHistoryRequest) => Promise<ImportStatus>): void => {
    setRequestError(null);
    start(request)
      .then((s) => {
        prevBusy.current = true;
        onStatus(s);
      })
      .catch((err: unknown) => {
        setRequestError(err instanceof ImportRequestError ? err.message : errorText(err));
      })
      .finally(() => {
        setConfirming(false);
      });
  };

  const nameOf = (key: string, m?: HaHistoryMeetpunt): string => meetpunten.get(key)?.name ?? m?.name ?? key;
  const imported = status !== null && status.job === "ha_import" && !busy ? haHistoryResult(status) : null;

  return (
    <section class="import-section">
      <h3>{nl.haTitle}</h3>
      <p class="note">{nl.haIntro}</p>

      <div class="row">
        <label class="field">
          <span>{nl.haFrom}</span>
          <input
            type="date"
            value={from}
            disabled={busy}
            max={localDate(Date.now() / 1000, timeZone)}
            onChange={(e) => {
              setFrom(e.currentTarget.value);
            }}
          />
          <small class="note">{nl.haFromHint}</small>
        </label>
        <label class="field">
          <span>{nl.haTo}</span>
          <input
            type="date"
            value={to}
            disabled={busy}
            onChange={(e) => {
              setTo(e.currentTarget.value);
            }}
          />
          <small class="note">{nl.haToHint}</small>
        </label>
      </div>
      {badRange && <p class="warn">{nl.haBadRange}</p>}

      <details>
        <summary>{nl.haMeetpunten(selected.size, all.length)}</summary>
        <div class="row">
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setChosen(null);
            }}
          >
            {nl.selectAll}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setChosen(new Set());
            }}
          >
            {nl.selectNone}
          </button>
        </div>
        {groupBy(all, (m) => m.group).map(([group, list]) => {
          const keys = list.map((m) => m.key);
          const allOn = keys.every((k) => selected.has(k));
          return (
            <fieldset key={group ?? ""}>
              <legend>
                <label class="inline">
                  <input
                    type="checkbox"
                    checked={allOn}
                    disabled={busy}
                    onChange={() => {
                      toggle(keys, !allOn);
                    }}
                  />
                  {group ?? nl.noGroup}
                </label>
              </legend>
              {list.map((m) => (
                <label class="inline" key={m.key}>
                  <input
                    type="checkbox"
                    checked={selected.has(m.key)}
                    disabled={busy}
                    onChange={(e) => {
                      toggle([m.key], e.currentTarget.checked);
                    }}
                  />
                  {m.name}
                  {m.entities.length === 0 && <small class="note"> ({nl.haNoEntities})</small>}
                </label>
              ))}
            </fieldset>
          );
        })}
      </details>
      {selected.size === 0 && <p class="warn">{nl.haNoMeetpunten}</p>}

      <div class="row-buttons">
        <button
          type="button"
          disabled={!canCheck}
          onClick={() => {
            run(startHaHistoryCheck);
          }}
        >
          {nl.haCheck}
        </button>
        <button
          type="button"
          class="primary"
          disabled={!canImport}
          onClick={() => {
            setConfirming(true);
          }}
        >
          {nl.haImport}
        </button>
        {canCheck && !checkMatches && <span class="note">{nl.haNeedsCheck}</span>}
      </div>

      {requestError !== null && (
        <div class="errors" role="alert">
          {requestError}
        </div>
      )}

      {busy && !isHaJob(status) && <p class="note">{nl.jobOtherBusy}</p>}
      {status !== null && busy && isHaJob(status) && (
        <div class="import-progress">
          <p>{status.job === "ha_check" ? nl.haChecking : nl.haImporting}</p>
          <progress value={status.progress ?? 0} max={1} />
          <span class="note">
            {" "}
            {nl.haProgress(status.done, status.total, status.current === null ? null : nameOf(status.current))}
          </span>
          <p class="note">{nl.importBusyNote}</p>
        </div>
      )}

      {status !== null && isHaJob(status) && status.state === "error" && status.message !== null && (
        <div class="errors" role="alert">
          <strong>{nl.haFailed}:</strong> {status.message}
        </div>
      )}

      {imported !== null && (
        <HaResultView title={nl.haResultTitle} result={imported} written nameOf={nameOf} timeZone={timeZone} />
      )}
      {check !== null && !busy && (imported === null || imported.finished_at < check.finished_at) && (
        <HaResultView
          title={nl.haCheckTitle}
          result={check}
          written={false}
          outdated={!checkMatches}
          nameOf={nameOf}
          timeZone={timeZone}
        />
      )}

      {confirming && (
        <div class="modal-back" role="presentation">
          <div class="modal" role="alertdialog" aria-modal="true" aria-labelledby="ha-confirm-title">
            <h2 id="ha-confirm-title">{nl.haConfirmTitle}</h2>
            {check !== null && (
              <p>{nl.haTotalsCheck(n(check.totals.points), n(check.totals.end_markers), n(check.totals.replaced))}</p>
            )}
            <p>{nl.haConfirmText}</p>
            <div class="row-buttons">
              <button
                type="button"
                class="primary"
                onClick={() => {
                  run(startHaHistoryImport);
                }}
              >
                {nl.haConfirmStart}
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

function problemText(p: HaHistoryProblem): string {
  if (p.code === "unit_mismatch") {
    return nl.haProblem.unit_mismatch(p.entity_id ?? "", p.source !== undefined ? nl.haSource[p.source] : "", p.unit ?? "–");
  }
  return nl.haProblem[p.code];
}

interface ResultProps {
  title: string;
  result: HaHistoryResult;
  /** true: an import result; false: a check (what would be written). */
  written: boolean;
  outdated?: boolean;
  nameOf: (key: string, m?: HaHistoryMeetpunt) => string;
  timeZone: string;
}

/** A check or import result per meetpunt (spec §3.8 "Job"). */
function HaResultView({ title, result, written, outdated = false, nameOf, timeZone }: ResultProps) {
  const t = result.totals;
  const r = result.request;
  const date = (ts: number | null): string | null => (ts === null ? null : formatDate(ts, timeZone));
  const totals = written ? nl.haTotalsImport : nl.haTotalsCheck;
  return (
    <div class="import-result">
      <h4>{title}</h4>
      <p>
        {nl.haWhen(formatDateTime(result.finished_at, timeZone), nl.importDuration(result.duration))}{" "}
        {nl.haRequest(date(r.from), date(r.to === null ? null : r.to - 1), r.keys === null ? null : r.keys.length)}
      </p>
      {outdated && <p class="warn">{nl.haCheckOutdated}</p>}
      <p>{totals(n(t.points), n(t.end_markers), n(t.replaced))}</p>
      {t.out_of_range + t.no_mean + t.unit_mismatch > 0 && (
        <p class="note">{nl.haSkipped(n(t.out_of_range), n(t.no_mean), n(t.unit_mismatch))}</p>
      )}
      <table class="sensor-table">
        <thead>
          <tr>
            <th>{nl.haColMeetpunt}</th>
            <th>{nl.haColPresent}</th>
            <th>{written ? nl.haColWritten : nl.haColWrites}</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(result.meetpunten).map(([key, m]) => (
            <tr key={key}>
              <td>{nameOf(key, m)}</td>
              <td>
                {nl.haPresent(nl.haDuration(m.present.full), nl.haDuration(m.present["5min"]), nl.haDuration(m.present.hour))}
              </td>
              <td>
                {m.writes.length === 0 && m.problems.length === 0 && <span class="note">{nl.haNothing}</span>}
                {m.writes.length > 0 && (
                  <ul class="plain-list">
                    {m.writes.map((w, i) => (
                      <li key={i}>
                        {nl.haWrite(
                          nl.haSource[w.source],
                          w.entity_id,
                          n(w.points),
                          formatDateTime(w.from, timeZone),
                          formatDateTime(w.to, timeZone),
                          w.replaced > 0 ? n(w.replaced) : null,
                        )}
                      </li>
                    ))}
                  </ul>
                )}
                {m.problems.length > 0 && (
                  <ul class="error-list">
                    {m.problems.map((p, i) => (
                      <li key={i}>{problemText(p)}</li>
                    ))}
                  </ul>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
