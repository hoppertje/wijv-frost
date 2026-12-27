import { useEffect, useState } from "preact/hooks";

import { formatDateTime } from "../format";
import { formatRange, parseRange } from "../hashstate";
import { nl } from "../strings";
import {
  currentSeason,
  fromLocalInput,
  localDate,
  PRESETS,
  type RangeSpec,
  type ResolvedRange,
  type Season,
  toLocalInput,
} from "../timerange";

interface Props {
  range: RangeSpec;
  resolved: ResolvedRange | null;
  seasons: readonly Season[];
  timeZone: string;
  now: number;
  onChange: (range: RangeSpec) => void;
}

const CUSTOM = "custom";

export function TimePicker({ range, resolved, seasons, timeZone, now, onChange }: Props) {
  const [editing, setEditing] = useState(false);
  const [fromText, setFromText] = useState("");
  const [toText, setToText] = useState("");
  const [error, setError] = useState(false);
  const hasSeason = currentSeason(seasons, localDate(now, timeZone)) !== null;

  useEffect(() => {
    if (resolved !== null) {
      setFromText(toLocalInput(resolved.from, timeZone));
      setToText(toLocalInput(resolved.to, timeZone));
    }
  }, [resolved?.from, resolved?.to, timeZone]);

  const selectValue = editing || range.kind === "custom" ? CUSTOM : formatRange(range);

  const select = (value: string): void => {
    if (value === CUSTOM) {
      setEditing(true);
      return;
    }
    const spec = parseRange(value);
    if (spec !== null) {
      setEditing(false);
      onChange(spec);
    }
  };

  const apply = (e: Event): void => {
    e.preventDefault();
    const from = fromLocalInput(fromText, timeZone);
    const to = fromLocalInput(toText, timeZone);
    if (from === null || to === null || to <= from) {
      setError(true);
      return;
    }
    setError(false);
    setEditing(false);
    onChange({ kind: "custom", from, to });
  };

  return (
    <div class="timepicker">
      <select
        aria-label={nl.timeRange}
        value={selectValue}
        onChange={(e) => {
          select(e.currentTarget.value);
        }}
      >
        {PRESETS.map((p) => (
          <option key={p} value={p} disabled={p === "season" && !hasSeason}>
            {nl.presets[p]}
            {p === "season" && !hasSeason ? ` (${nl.noSeason})` : ""}
          </option>
        ))}
        {seasons.map((s) => (
          <option key={s.name} value={formatRange({ kind: "season", name: s.name })}>
            {s.name}
          </option>
        ))}
        <option value={CUSTOM}>{nl.custom}</option>
      </select>
      {selectValue === CUSTOM && (
        <form class="custom-range" onSubmit={apply}>
          <label>
            {nl.customFrom}{" "}
            <input
              type="datetime-local"
              value={fromText}
              onInput={(e) => {
                setFromText(e.currentTarget.value);
              }}
            />
          </label>
          <label>
            {nl.customTo}{" "}
            <input
              type="datetime-local"
              value={toText}
              onInput={(e) => {
                setToText(e.currentTarget.value);
              }}
            />
          </label>
          <button type="submit">{nl.apply}</button>
          {editing && range.kind !== "custom" && (
            <button
              type="button"
              onClick={() => {
                setEditing(false);
                setError(false);
              }}
            >
              {nl.cancel}
            </button>
          )}
          {error && <span role="alert">{nl.invalidRange}</span>}
        </form>
      )}
      {selectValue !== CUSTOM && resolved !== null && (
        <span class="range-text">
          {formatDateTime(resolved.from, timeZone)} – {formatDateTime(resolved.to, timeZone)}
        </span>
      )}
    </div>
  );
}
