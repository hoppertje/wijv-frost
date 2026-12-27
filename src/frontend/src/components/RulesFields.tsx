import type { Band, SaveRules } from "../api";
import { bandOverlaps } from "../editing";
import { nl } from "../strings";
import { NumberField } from "./SaveErrorDialog";

interface Props {
  rules: SaveRules;
  unit: string | null;
  onChange: (patch: Partial<SaveRules>) => void;
}

/** Deadband, min interval and the bands table: a meetpunt's own rules or one preset level. */
export function RulesFields({ rules, unit, onChange }: Props) {
  const setBand = (i: number, patch: Partial<Band>): void => {
    onChange({ bands: rules.bands.map((b, j) => (j === i ? { ...b, ...patch } : b)) });
  };
  const overlaps = bandOverlaps(rules.bands);
  return (
    <>
      <div class="row">
        <NumberField
          label={`${nl.deadband}${unit !== null ? ` (${unit})` : ""}`}
          value={rules.deadband}
          onChange={(v) => {
            if (v !== null) onChange({ deadband: v });
          }}
        />
        <NumberField
          label={nl.minInterval}
          value={rules.min_interval}
          onChange={(v) => {
            if (v !== null) onChange({ min_interval: v });
          }}
        />
      </div>
      <fieldset>
        <legend>{nl.bands}</legend>
        {rules.bands.map((b, i) => (
          <div class="row" key={i}>
            <NumberField
              label={nl.bandFrom}
              value={b.from}
              onChange={(v) => {
                if (v !== null) setBand(i, { from: v });
              }}
            />
            <NumberField
              label={nl.bandTo}
              value={b.to}
              onChange={(v) => {
                if (v !== null) setBand(i, { to: v });
              }}
            />
            <NumberField
              label={nl.deadband}
              value={b.deadband}
              onChange={(v) => {
                if (v !== null) setBand(i, { deadband: v });
              }}
            />
            <NumberField
              label={nl.minInterval}
              value={b.min_interval}
              onChange={(v) => {
                if (v !== null) setBand(i, { min_interval: v });
              }}
            />
            <button
              type="button"
              onClick={() => {
                onChange({ bands: rules.bands.filter((_, j) => j !== i) });
              }}
            >
              {nl.remove}
            </button>
          </div>
        ))}
        {overlaps.map(([a, b]) => (
          <p key={`${String(a)}-${String(b)}`} class="field-error" role="alert">
            {nl.bandOverlap(a, b)}
          </p>
        ))}
        <button
          type="button"
          onClick={() => {
            const last = rules.bands[rules.bands.length - 1];
            const from = last?.to ?? 0;
            onChange({
              bands: [...rules.bands, { from, to: from + 10, deadband: rules.deadband, min_interval: rules.min_interval }],
            });
          }}
        >
          {nl.addBand}
        </button>
      </fieldset>
    </>
  );
}
