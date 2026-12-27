import { useEffect, useState } from "preact/hooks";

import { type MeetpuntConfig, saveConfig, type SettingsFile, type SettingsResponse, type UnitPresets } from "../api";
import { bandOverlaps } from "../editing";
import { LEVELS, normalizeUnit, presetsFor } from "../presets";
import { nl } from "../strings";
import { RulesFields } from "./RulesFields";
import { asSaveError } from "./SaveErrorDialog";
import type { SaveError } from "../api";

interface Props {
  data: SettingsResponse;
  meetpunten: readonly MeetpuntConfig[];
  onSaved: () => void;
  onError: (err: SaveError) => void;
}

type Season = SettingsFile["seasons"][number];

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

/** Instellingen (spec §6.5): seasons and detail presets, saved together with `PUT api/settings`. */
export function SettingsPage({ data, meetpunten, onSaved, onError }: Props) {
  const [seasons, setSeasons] = useState<Season[]>(data.config.seasons);
  const [presets, setPresets] = useState<UnitPresets[]>(data.config.presets);
  const [busy, setBusy] = useState(false);
  // A reload (new hash) replaces local edits.
  useEffect(() => {
    setSeasons(data.config.seasons);
    setPresets(data.config.presets);
  }, [data.hash, data.config.seasons, data.config.presets]);

  const update = (i: number, patch: Partial<Season>): void => {
    setSeasons(seasons.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  };
  const dirty =
    JSON.stringify(seasons) !== JSON.stringify(data.config.seasons) ||
    JSON.stringify(presets) !== JSON.stringify(data.config.presets);
  const invalid = presets.some((p) => LEVELS.some((l) => bandOverlaps(p[l].bands).length > 0));

  return (
    <div class="page-wide">
      <h3>{nl.seasons}</h3>
      <p class="note">{nl.seasonsHint}</p>
      <table class="season-table">
        <thead>
          <tr>
            <th>{nl.seasonName}</th>
            <th>{nl.seasonStart}</th>
            <th>{nl.seasonEnd}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {seasons.map((s, i) => (
            <tr key={i}>
              <td>
                <input
                  type="text"
                  aria-label={nl.seasonName}
                  value={s.name}
                  onInput={(e) => {
                    update(i, { name: e.currentTarget.value });
                  }}
                />
              </td>
              <td>
                <input
                  type="date"
                  aria-label={nl.seasonStart}
                  value={s.start}
                  onInput={(e) => {
                    update(i, { start: e.currentTarget.value });
                  }}
                />
              </td>
              <td>
                <input
                  type="date"
                  aria-label={nl.seasonEnd}
                  value={s.end}
                  onInput={(e) => {
                    update(i, { end: e.currentTarget.value });
                  }}
                />
              </td>
              <td>
                <button
                  type="button"
                  onClick={() => {
                    setSeasons(seasons.filter((_, j) => j !== i));
                  }}
                >
                  {nl.remove}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div class="row-buttons">
        <button
          type="button"
          onClick={() => {
            const last = seasons[seasons.length - 1];
            const year = last === undefined ? new Date().getFullYear() : Number(last.start.slice(0, 4)) + 1;
            setSeasons([
              ...seasons,
              { name: nl.newSeasonName(year), start: `${String(year)}-11-01`, end: `${String(year + 1)}-03-31` },
            ]);
          }}
        >
          {nl.addSeason}
        </button>
      </div>

      <PresetsSection
        presets={presets}
        defaults={data.default_presets}
        meetpunten={meetpunten}
        onChange={setPresets}
      />

      <div class="row-buttons">
        <span class="spacer" />
        <button
          type="button"
          disabled={!dirty || busy}
          onClick={() => {
            setSeasons(data.config.seasons);
            setPresets(data.config.presets);
          }}
        >
          {nl.cancel}
        </button>
        <button
          type="button"
          class="primary"
          disabled={!dirty || busy || invalid}
          onClick={() => {
            setBusy(true);
            saveConfig("settings", data.hash, { ...data.config, seasons, presets })
              .then(onSaved, (err: unknown) => {
                onError(asSaveError(err));
              })
              .finally(() => {
                setBusy(false);
              });
          }}
        >
          {busy ? nl.saving : nl.save}
        </button>
      </div>
    </div>
  );
}

/** The detail presets per unit (spec §6.5); "Overige eenheden" (unit null) always last. */
function PresetsSection(props: {
  presets: UnitPresets[];
  defaults: readonly UnitPresets[];
  meetpunten: readonly MeetpuntConfig[];
  onChange: (next: UnitPresets[]) => void;
}) {
  const { presets, defaults, meetpunten, onChange } = props;
  const [adding, setAdding] = useState("");
  const usedBy = (entry: UnitPresets): number =>
    meetpunten.filter((m) => m.detail !== "custom" && presetsFor(m.unit, presets) === entry).length;
  const own = new Set(presets.map((p) => p.unit));
  const candidates = [
    ...new Set([
      ...meetpunten.map((m) => normalizeUnit(m.unit)).filter((u): u is string => u !== null),
      ...defaults.map((d) => d.unit).filter((u): u is string => u !== null),
    ]),
  ]
    .filter((u) => !own.has(u))
    .sort();
  const ordered = [...presets.filter((p) => p.unit !== null), ...presets.filter((p) => p.unit === null)];
  const replace = (entry: UnitPresets, next: UnitPresets | null): void => {
    onChange(ordered.flatMap((p) => (p === entry ? (next === null ? [] : [next]) : [p])));
  };

  return (
    <>
      <h3>{nl.presetsTitle}</h3>
      <p class="note">{nl.presetsHint}</p>
      {ordered.map((entry) => (
        <details key={entry.unit ?? ""} class="preset-unit">
          <summary>
            {entry.unit ?? nl.otherUnits} <small class="note">· {nl.presetsUsedBy(usedBy(entry))}</small>
          </summary>
          {LEVELS.map((level) => (
            <section key={level}>
              <h4>{nl.detail[level]}</h4>
              <RulesFields
                rules={entry[level]}
                unit={entry.unit}
                onChange={(patch) => {
                  replace(entry, { ...entry, [level]: { ...entry[level], ...patch } });
                }}
              />
            </section>
          ))}
          {entry.unit !== null && (
            <div class="row-buttons">
              <button
                type="button"
                class="danger"
                onClick={() => {
                  replace(entry, null);
                }}
              >
                {nl.removeUnitPresets}
              </button>
            </div>
          )}
        </details>
      ))}
      <div class="row-buttons">
        <select
          value={adding}
          aria-label={nl.addUnitPresets}
          onChange={(e) => {
            setAdding(e.currentTarget.value);
          }}
        >
          <option value="">{nl.chooseUnit}</option>
          {candidates.map((u) => (
            <option key={u} value={u}>
              {u}
            </option>
          ))}
        </select>
        <button
          type="button"
          disabled={adding === ""}
          onClick={() => {
            const base = defaults.find((d) => d.unit === adding) ?? presetsFor(null, presets);
            if (base === undefined) return;
            const entry: UnitPresets = { ...clone(base), unit: adding };
            onChange([...ordered.filter((p) => p.unit !== null), entry, ...ordered.filter((p) => p.unit === null)]);
            setAdding("");
          }}
        >
          {nl.addUnitPresets}
        </button>
        <span class="spacer" />
        <button
          type="button"
          onClick={() => {
            if (window.confirm(nl.confirmResetPresets)) onChange(clone([...defaults]));
          }}
        >
          {nl.resetPresets}
        </button>
      </div>
    </>
  );
}
