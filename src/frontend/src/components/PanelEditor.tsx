import type { LinePanelConfig, MeetpuntConfig, PanelConfig, StatPanelConfig } from "../api";
import { groupBy, isRetired } from "../editing";
import { nl } from "../strings";
import { NumberField } from "./SaveErrorDialog";

const DEFAULT_COLOUR = "#1e88e5";
const REFERENCE_COLOUR = "#888888";
/** Group label for "Buiten gebruik" meetpunten; cannot clash with a user group name. */
const RETIRED = "\u0000retired";

interface Props {
  panel: PanelConfig;
  meetpunten: readonly MeetpuntConfig[];
  onChange: (panel: PanelConfig) => void;
}

/** Editor form of one panel (spec §6.3); the panel itself above it is the live preview. */
export function PanelEditor({ panel, meetpunten, onChange }: Props) {
  return panel.type === "line" ? (
    <LineEditor panel={panel} meetpunten={meetpunten} onChange={onChange} />
  ) : (
    <StatEditor panel={panel} meetpunten={meetpunten} onChange={onChange} />
  );
}

/** A <select> of meetpunten grouped by `group`; "Buiten gebruik" ones in a group at the end. */
function MeetpuntSelect(props: {
  options: readonly MeetpuntConfig[];
  value: string;
  placeholder: string;
  onPick: (key: string) => void;
}) {
  const groups = groupBy(props.options, (m) => (isRetired(m) ? RETIRED : m.group));
  const ordered = [...groups.filter(([g]) => g !== RETIRED), ...groups.filter(([g]) => g === RETIRED)];
  return (
    <select
      value={props.value}
      onChange={(e) => {
        props.onPick(e.currentTarget.value);
      }}
    >
      <option value="">{props.placeholder}</option>
      {ordered.map(([group, list]) => (
        <optgroup key={group ?? ""} label={group === RETIRED ? nl.health.retired : (group ?? nl.noGroup)}>
          {list.map((m) => (
            <option key={m.key} value={m.key}>
              {m.name}
              {m.unit !== null ? ` (${m.unit})` : ""}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );
}

function LineEditor({ panel, meetpunten, onChange }: { panel: LinePanelConfig; meetpunten: readonly MeetpuntConfig[]; onChange: (p: PanelConfig) => void }) {
  const byKey = new Map(meetpunten.map((m) => [m.key, m]));
  const first = panel.sensors[0];
  const unit = first === undefined ? undefined : (byKey.get(first.key)?.unit ?? null);
  const chosen = new Set(panel.sensors.map((s) => s.key));
  const available = meetpunten.filter((m) => !chosen.has(m.key) && (unit === undefined || m.unit === unit));
  const set = (patch: Partial<LinePanelConfig>): void => {
    onChange({ ...panel, ...patch });
  };

  return (
    <div class="editor">
      <label class="field">
        <span>{nl.title}</span>
        <input
          type="text"
          value={panel.title}
          onInput={(e) => {
            set({ title: e.currentTarget.value });
          }}
        />
      </label>

      <fieldset>
        <legend>{nl.sensors}</legend>
        {panel.sensors.map((s, i) => (
          <div class="row" key={s.key}>
            <span class="grow">{byKey.get(s.key)?.name ?? nl.unknownMeetpunt(s.key)}</span>
            <label class="inline">
              <input
                type="checkbox"
                checked={s.color === null}
                onChange={(e) => {
                  const sensors = [...panel.sensors];
                  sensors[i] = { ...s, color: e.currentTarget.checked ? null : DEFAULT_COLOUR };
                  set({ sensors });
                }}
              />
              {nl.colourAuto}
            </label>
            {s.color !== null && (
              <input
                type="color"
                aria-label={nl.colour}
                value={s.color}
                onInput={(e) => {
                  const sensors = [...panel.sensors];
                  sensors[i] = { ...s, color: e.currentTarget.value };
                  set({ sensors });
                }}
              />
            )}
            <button
              type="button"
              onClick={() => {
                set({ sensors: panel.sensors.filter((_, j) => j !== i) });
              }}
            >
              {nl.remove}
            </button>
          </div>
        ))}
        <MeetpuntSelect
          options={available}
          value=""
          placeholder={nl.addSensor}
          onPick={(key) => {
            if (key !== "") set({ sensors: [...panel.sensors, { key, color: null }] });
          }}
        />
        {unit !== undefined && <small class="note">{nl.sameUnitOnly(unit ?? nl.noUnit)}</small>}
      </fieldset>

      <fieldset>
        <legend>{nl.yAxis}</legend>
        <div class="row">
          <NumberField
            label={nl.ySoftMin}
            value={panel.y_soft_min}
            optional
            onChange={(v) => {
              set({ y_soft_min: v });
            }}
          />
          <NumberField
            label={nl.ySoftMax}
            value={panel.y_soft_max}
            optional
            onChange={(v) => {
              set({ y_soft_max: v });
            }}
          />
        </div>
        <small class="note">{nl.ySoftHint}</small>
      </fieldset>

      <fieldset>
        <legend>{nl.referenceLines}</legend>
        {panel.reference_lines.map((r, i) => {
          const update = (patch: Partial<typeof r>): void => {
            const lines = [...panel.reference_lines];
            lines[i] = { ...r, ...patch };
            set({ reference_lines: lines });
          };
          return (
            <div class="row" key={i}>
              <NumberField
                label={nl.refValue}
                value={r.value}
                onChange={(v) => {
                  if (v !== null) update({ value: v });
                }}
              />
              <label class="field">
                <span>{nl.refLabel}</span>
                <input
                  type="text"
                  value={r.label}
                  onInput={(e) => {
                    update({ label: e.currentTarget.value });
                  }}
                />
              </label>
              <label class="field">
                <span>{nl.colour}</span>
                <input
                  type="color"
                  value={r.color ?? REFERENCE_COLOUR}
                  onInput={(e) => {
                    update({ color: e.currentTarget.value });
                  }}
                />
              </label>
              <button
                type="button"
                onClick={() => {
                  set({ reference_lines: panel.reference_lines.filter((_, j) => j !== i) });
                }}
              >
                {nl.remove}
              </button>
            </div>
          );
        })}
        <button
          type="button"
          onClick={() => {
            set({ reference_lines: [...panel.reference_lines, { value: 0, label: "", color: REFERENCE_COLOUR }] });
          }}
        >
          {nl.addReferenceLine}
        </button>
      </fieldset>

      <label class="inline">
        <input
          type="checkbox"
          checked={panel.show_band}
          onChange={(e) => {
            set({ show_band: e.currentTarget.checked });
          }}
        />
        {nl.showBand}
      </label>
    </div>
  );
}

function StatEditor({ panel, meetpunten, onChange }: { panel: StatPanelConfig; meetpunten: readonly MeetpuntConfig[]; onChange: (p: PanelConfig) => void }) {
  const set = (patch: Partial<StatPanelConfig>): void => {
    onChange({ ...panel, ...patch });
  };
  return (
    <div class="editor">
      <label class="field">
        <span>{nl.title}</span>
        <input
          type="text"
          value={panel.title}
          placeholder={meetpunten.find((m) => m.key === panel.sensor)?.name ?? ""}
          onInput={(e) => {
            set({ title: e.currentTarget.value });
          }}
        />
      </label>
      <label class="field">
        <span>{nl.statSensor}</span>
        <MeetpuntSelect
          options={meetpunten}
          value={panel.sensor}
          placeholder={nl.chooseSensor}
          onPick={(key) => {
            if (key !== "") set({ sensor: key });
          }}
        />
      </label>
      <label class="inline">
        <input
          type="checkbox"
          checked={panel.show_range_min_max}
          onChange={(e) => {
            set({ show_range_min_max: e.currentTarget.checked });
          }}
        />
        {nl.showRangeMinMax}
      </label>
    </div>
  );
}
