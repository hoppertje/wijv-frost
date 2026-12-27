import { useEffect, useMemo, useState } from "preact/hooks";

import type { ImportPreview, ImportProblem, ImportSource } from "../api";
import { formatDate, formatNumber } from "../format";
import {
  chooseNew,
  defUnit,
  type ExistingMeetpunt,
  type MappingState,
  matchesFilter,
  setChoice,
  sortSources,
  targetOptions,
  updateDef,
  usedDefs,
} from "../importmapping";
import { nl } from "../strings";

const NEW = "__new__";

interface Props {
  preview: ImportPreview;
  state: MappingState;
  onChange: (state: MappingState) => void;
  existing: readonly ExistingMeetpunt[];
  timeZone: string;
  /** Changes when the table is (re)loaded from the server; rows are re-sorted then only. */
  orderKey: number;
  disabled: boolean;
}

/** Text of a problem from the backend analysis, with meetpunt names. */
export function problemText(p: ImportProblem, nameOf: (key: string) => string): string {
  const unit = (u: string | null | undefined): string => u ?? nl.importNoUnit;
  return nl.importProblem(
    p.code,
    p.source ?? "",
    p.key !== undefined ? nameOf(p.key) : "",
    unit(p.source_unit),
    unit(p.meetpunt_unit),
    String(p.decimals ?? ""),
    String(p.stored ?? ""),
  );
}

/** The mapping table of the import (spec §3.7 step 2): one row per source series. */
export function ImportMappingTable({ preview, state, onChange, existing, timeZone, orderKey, disabled }: Props) {
  const [filter, setFilter] = useState("");
  const [onlyMapped, setOnlyMapped] = useState(false);
  const [order, setOrder] = useState<string[]>([]);

  const existingNames = useMemo(() => new Map(existing.map((m) => [m.key, m.name])), [existing]);
  const nameOf = (key: string): string =>
    existingNames.get(key) ?? state.defs.find((d) => d.key === key)?.name ?? key;
  const label = (source: string): string =>
    preview.sources.find((s) => s.source === source)?.friendly_name ?? source;

  useEffect(() => {
    setOrder(sortSources(preview.sources, state.mapping, nameOf).map((s) => s.source));
    // Re-sort only on a (re)load, so rows do not jump while the user edits.
  }, [orderKey]);

  const bySource = useMemo(() => new Map(preview.sources.map((s) => [s.source, s])), [preview.sources]);
  const rows = order
    .map((src) => bySource.get(src))
    .filter((s): s is ImportSource => s !== undefined)
    .filter((s) => {
      const key = state.mapping[s.source] ?? null;
      if (onlyMapped && key === null) return false;
      return matchesFilter(s, filter, key === null ? null : nameOf(key));
    });
  const groups = [...new Set(existing.map((m) => m.group).filter((g): g is string => g !== null))].sort();
  const defs = usedDefs(state);
  const keyProblems = preview.problems.filter((p) => p.source === undefined);
  const date = (ts: number): string => formatDate(ts, timeZone);

  const choose = (s: ImportSource, value: string): void => {
    if (value === NEW) onChange(chooseNew(state, s, existingNames.keys()));
    else onChange(setChoice(state, s.source, value === "" ? null : value));
  };

  return (
    <div class="import-mapping">
      <h4>{nl.importMappingTitle}</h4>
      <p class="note">{nl.importMappingHelp}</p>
      {preview.mapping_file.errors.length > 0 && (
        <div class="errors">
          {nl.importMappingFileErrors}
          <ul class="error-list">
            {preview.mapping_file.errors.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        </div>
      )}
      {preview.mapping_file.unknown_sources.length > 0 && (
        <p class="warn">{nl.importUnknownSources(preview.mapping_file.unknown_sources.join(", "))}</p>
      )}
      <div class="row">
        <label class="field">
          <span>{nl.importFilter}</span>
          <input type="text" value={filter} onInput={(e) => { setFilter(e.currentTarget.value); }} />
        </label>
        <label class="inline">
          <input type="checkbox" checked={onlyMapped} onChange={(e) => { setOnlyMapped(e.currentTarget.checked); }} />
          {nl.importOnlyMapped}
        </label>
        <span class="note">{nl.importRows(rows.length, preview.sources.length)}</span>
      </div>
      <div class="import-table-wrap">
        <table class="sensor-table import-table">
          <thead>
            <tr>
              <th>{nl.importColSource}</th>
              <th>{nl.importColUnit}</th>
              <th class="num">{nl.importColCount}</th>
              <th>{nl.importColPeriod}</th>
              <th>{nl.importColTarget}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => {
              const key = state.mapping[s.source] ?? null;
              const options = targetOptions(s, state, preview.sources, existing);
              const problems = preview.problems.filter((p) => p.source === s.source);
              const overlaps = preview.overlaps.filter((o) => o.earlier === s.source || o.later === s.source);
              const target = key !== null ? preview.targets[key] : undefined;
              const liveFrom = target?.live_from ?? null;
              const unlisted = key !== null && !options.some((o) => o.key === key) ? key : null;
              return (
                <tr key={s.source} class={key === null ? "skipped" : problems.length > 0 ? "problem" : ""}>
                  <td>
                    {s.friendly_name ?? s.source}
                    <br />
                    <small class="note">{s.source}</small>
                  </td>
                  <td>{s.unit ?? nl.importNoUnit}</td>
                  <td class="num">{formatNumber(s.count, 0)}</td>
                  <td class="nowrap">{nl.importPeriod(date(s.first), date(s.last))}</td>
                  <td>
                    <select
                      value={key ?? ""}
                      disabled={disabled}
                      onChange={(e) => {
                        choose(s, e.currentTarget.value);
                      }}
                    >
                      <option value="">{nl.importSkip}</option>
                      <option value={NEW}>{nl.importNewOption}</option>
                      {unlisted !== null && <option value={unlisted}>{nameOf(unlisted)}</option>}
                      <optgroup label={nl.importExistingGroup}>
                        {options
                          .filter((o) => !o.isNew)
                          .map((o) => (
                            <option key={o.key} value={o.key}>
                              {o.name}
                            </option>
                          ))}
                      </optgroup>
                      <optgroup label={nl.importNewGroup}>
                        {options
                          .filter((o) => o.isNew)
                          .map((o) => (
                            <option key={o.key} value={o.key}>
                              {o.name + nl.importNewSuffix}
                            </option>
                          ))}
                      </optgroup>
                    </select>
                    {problems.map((p, i) => (
                      <div key={`p${String(i)}`} class="field-error">
                        {problemText(p, nameOf)}
                      </div>
                    ))}
                    {overlaps.map((o, i) => {
                      const other = o.earlier === s.source ? o.later : o.earlier;
                      return (
                        <div key={`o${String(i)}`} class="warn">
                          {nl.importOverlap(label(other), date(o.from), date(o.to), o.later === s.source)}
                        </div>
                      );
                    })}
                    {liveFrom !== null && s.last >= liveFrom && (
                      <div class="note">{nl.importLiveCut(date(liveFrom))}</div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {defs.length > 0 && (
        <>
          <h4>{nl.importNewTitle}</h4>
          <p class="note">{nl.importNewHelp}</p>
          <datalist id="import-groups">
            {groups.map((g) => (
              <option key={g} value={g} />
            ))}
          </datalist>
          <table class="sensor-table">
            <thead>
              <tr>
                <th>{nl.importNewKey}</th>
                <th>{nl.importNewName}</th>
                <th>{nl.importNewGroupLabel}</th>
                <th>{nl.importColUnit}</th>
                <th>{nl.importColSource}</th>
              </tr>
            </thead>
            <tbody>
              {defs.map((d) => {
                const n = Object.values(state.mapping).filter((k) => k === d.key).length;
                const unit = defUnit(d, preview.sources, state.mapping);
                const problems = keyProblems.filter((p) => p.key === d.key);
                return (
                  <tr key={d.key}>
                    <td>
                      <code>{d.key}</code>
                    </td>
                    <td>
                      <input
                        type="text"
                        value={d.name}
                        disabled={disabled}
                        aria-invalid={d.name.trim() === ""}
                        onInput={(e) => {
                          onChange(updateDef(state, d.key, { name: e.currentTarget.value }));
                        }}
                      />
                      {problems.map((p, i) => (
                        <div key={i} class="field-error">
                          {problemText(p, nameOf)}
                        </div>
                      ))}
                    </td>
                    <td>
                      <input
                        type="text"
                        list="import-groups"
                        value={d.group ?? ""}
                        disabled={disabled}
                        onInput={(e) => {
                          const g = e.currentTarget.value;
                          onChange(updateDef(state, d.key, { group: g.trim() === "" ? null : g }));
                        }}
                      />
                    </td>
                    <td>{unit ?? nl.importNoUnit}</td>
                    <td>{nl.importNewSources(n)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
