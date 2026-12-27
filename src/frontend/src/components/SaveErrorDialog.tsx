import { useEffect, useState } from "preact/hooks";

import { SaveError } from "../api";
import { parseNumber } from "../editing";
import { nl } from "../strings";

/** Turn anything thrown by a save into a SaveError. */
export function asSaveError(err: unknown): SaveError {
  return err instanceof SaveError ? err : new SaveError("other", err instanceof Error ? err.message : String(err));
}

interface Props {
  error: SaveError | null;
  /** 409: discard local edits and load the file again. */
  onReload: () => void;
  onClose: () => void;
}

/** 409 → offer to reload; 422 → list the validation errors; other → the message. */
export function SaveErrorDialog({ error, onReload, onClose }: Props) {
  if (error === null) return null;
  const conflict = error.kind === "conflict";
  return (
    <div class="modal-back" role="presentation">
      <div class="modal" role="alertdialog" aria-modal="true" aria-labelledby="save-error-title">
        <h2 id="save-error-title">{conflict ? nl.conflictTitle : error.kind === "invalid" ? nl.invalidTitle : nl.saveFailed}</h2>
        <p>{conflict ? nl.conflictText : error.message}</p>
        {error.errors.length > 0 && (
          <ul class="error-list">
            {error.errors.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        )}
        <div class="row-buttons">
          {conflict && (
            <button type="button" class="primary" onClick={onReload}>
              {nl.conflictReload}
            </button>
          )}
          <button type="button" onClick={onClose}>
            {nl.close}
          </button>
        </div>
      </div>
    </div>
  );
}

interface NumberFieldProps {
  label: string;
  value: number | null;
  onChange: (value: number | null) => void;
  /** Empty allowed (→ null). */
  optional?: boolean;
  disabled?: boolean;
  hint?: string | undefined;
}

/** A number input that accepts a decimal comma; invalid text is shown but not passed on. */
export function NumberField({ label, value, onChange, optional = false, disabled = false, hint }: NumberFieldProps) {
  const [text, setText] = useState(value === null ? "" : String(value).replace(".", ","));
  useEffect(() => {
    const parsed = parseNumber(text);
    if (parsed !== value) setText(value === null ? "" : String(value).replace(".", ","));
    // Only follow outside changes of the value; local typing is kept as typed.
  }, [value]);
  const parsed = parseNumber(text);
  const invalid = parsed === undefined || (parsed === null && !optional);
  return (
    <label class="field">
      <span>{label}</span>
      <input
        type="text"
        inputMode="decimal"
        value={text}
        disabled={disabled}
        aria-invalid={invalid}
        onInput={(e) => {
          const t = e.currentTarget.value;
          setText(t);
          const p = parseNumber(t);
          if (p !== undefined && (p !== null || optional)) onChange(p);
        }}
      />
      {invalid && <small class="field-error">{nl.invalidNumber}</small>}
      {hint !== undefined && <small class="note">{hint}</small>}
    </label>
  );
}
