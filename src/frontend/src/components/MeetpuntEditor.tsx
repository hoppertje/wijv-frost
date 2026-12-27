import { useState } from "preact/hooks";

import type { Detail, HealthState, MeetpuntConfig, UnitPresets } from "../api";
import { bandOverlaps, isRetired } from "../editing";
import { formatDate } from "../format";
import { editRules, LEVELS, rulesFor, withDetail } from "../presets";
import { nl } from "../strings";
import { RulesFields } from "./RulesFields";
import { NumberField } from "./SaveErrorDialog";

interface Props {
  meetpunt: MeetpuntConfig;
  health: HealthState;
  presets: readonly UnitPresets[];
  hasData: boolean;
  ignored: number;
  timeZone: string;
  onSave: (next: MeetpuntConfig) => void;
  onRetire: () => void;
  onRemove: () => void;
  onCancel: () => void;
}

const toTs = (iso: string): number => Math.floor(Date.parse(iso) / 1000);
const DETAILS: readonly Detail[] = [...LEVELS, "custom"];

/** Edit one meetpunt (spec §6.4): name/group/enabled/detail level, "Geavanceerd", "Technische details". */
export function MeetpuntEditor({ meetpunt, health, presets, hasData, ignored, timeZone, onSave, onRetire, onRemove, onCancel }: Props) {
  const [draft, setDraft] = useState<MeetpuntConfig>(meetpunt);
  const set = (patch: Partial<MeetpuntConfig>): void => {
    setDraft((d) => ({ ...d, ...patch }));
  };
  const rules = rulesFor(draft, presets);
  const overlaps = bandOverlaps(rules.bands);
  const current = meetpunt.entities.find((p) => p.to === null)?.entity_id ?? null;

  return (
    <div class="editor">
      <label class="field">
        <span>{nl.name}</span>
        <input
          type="text"
          value={draft.name}
          onInput={(e) => {
            set({ name: e.currentTarget.value });
          }}
        />
      </label>
      <label class="field">
        <span>{nl.group}</span>
        <input
          type="text"
          value={draft.group ?? ""}
          onInput={(e) => {
            const g = e.currentTarget.value;
            set({ group: g.trim() === "" ? null : g });
          }}
        />
      </label>
      <label class="inline">
        <input
          type="checkbox"
          checked={draft.enabled}
          onChange={(e) => {
            set({ enabled: e.currentTarget.checked });
          }}
        />
        {nl.enabled}
      </label>

      <label class="field">
        <span>{nl.detailLevel}</span>
        <select
          value={draft.detail}
          onChange={(e) => {
            setDraft(withDetail(draft, e.currentTarget.value as Detail, presets));
          }}
        >
          {DETAILS.map((d) => (
            <option key={d} value={d}>
              {nl.detail[d]}
            </option>
          ))}
        </select>
        <small class="note">{draft.detail === "custom" ? nl.customHint : nl.detailHint}</small>
      </label>

      <details>
        <summary>{nl.advanced}</summary>
        <div class="row">
          <NumberField
            label={nl.decimals}
            value={draft.decimals}
            disabled={hasData}
            hint={hasData ? nl.decimalsLocked : undefined}
            onChange={(v) => {
              if (v !== null) set({ decimals: v });
            }}
          />
          <NumberField
            label={nl.maxInterval}
            value={draft.max_interval}
            onChange={(v) => {
              if (v !== null) set({ max_interval: v });
            }}
          />
          <NumberField
            label={nl.staleTimeout}
            value={draft.stale_timeout}
            optional
            onChange={(v) => {
              set({ stale_timeout: v });
            }}
          />
        </div>
        <div class="row">
          <NumberField
            label={nl.validMin}
            value={draft.valid_min}
            optional
            onChange={(v) => {
              set({ valid_min: v });
            }}
          />
          <NumberField
            label={nl.validMax}
            value={draft.valid_max}
            optional
            onChange={(v) => {
              set({ valid_max: v });
            }}
          />
        </div>
        {draft.detail !== "custom" && <p class="note">{nl.presetRulesNote(nl.detail[draft.detail])}</p>}
        <RulesFields
          rules={rules}
          unit={draft.unit}
          onChange={(patch) => {
            setDraft(editRules(draft, patch, presets));
          }}
        />
      </details>

      <details>
        <summary>{nl.technical}</summary>
        <p>
          {nl.key}: <code>{meetpunt.key}</code>
        </p>
        <p>
          {nl.currentEntity}: <code>{current ?? nl.none}</code>
        </p>
        {meetpunt.entities.length === 0 && <p class="note">{nl.noPeriods}</p>}
        <ul>
          {meetpunt.entities.map((p) => (
            <li key={`${p.entity_id}-${p.from}`}>
              {nl.periodLine(
                p.entity_id,
                formatDate(toTs(p.from), timeZone),
                p.to === null ? null : formatDate(toTs(p.to), timeZone),
                nl.periodSource[p.source],
              )}
            </li>
          ))}
        </ul>
        <p>{nl.ignoredCount(ignored)}</p>
      </details>

      {!isRetired(meetpunt) && health === "not_found" && <p class="note">{nl.retireHint}</p>}
      <div class="row-buttons">
        {!isRetired(meetpunt) && (
          <button
            type="button"
            class={health === "not_found" ? "primary" : ""}
            onClick={() => {
              if (window.confirm(nl.confirmRetire(meetpunt.name))) onRetire();
            }}
          >
            {nl.retire}
          </button>
        )}
        <button
          type="button"
          class="danger"
          onClick={() => {
            if (window.confirm(nl.confirmRemoveMeetpunt(meetpunt.name))) onRemove();
          }}
        >
          {nl.removeMeetpunt}
        </button>
        <span class="spacer" />
        <button type="button" onClick={onCancel}>
          {nl.cancel}
        </button>
        <button
          type="button"
          class="primary"
          disabled={overlaps.length > 0 || draft.name.trim() === ""}
          onClick={() => {
            onSave(draft);
          }}
        >
          {nl.save}
        </button>
      </div>
    </div>
  );
}
