import { useEffect, useRef } from "preact/hooks";

import { nl } from "../strings";

interface Props {
  onExportCsv: () => void;
  /** Omitted for panels without a chart (stat panels). */
  onSavePng?: () => void;
}

/** The ⋮ menu in a panel header (spec §6.2): Exporteer CSV, Opslaan als PNG. */
export function PanelMenu({ onExportCsv, onSavePng }: Props) {
  const ref = useRef<HTMLDetailsElement>(null);

  // Close when clicking elsewhere.
  useEffect(() => {
    const onDoc = (e: MouseEvent): void => {
      const el = ref.current;
      if (el?.open === true && !el.contains(e.target as Node)) el.open = false;
    };
    document.addEventListener("click", onDoc);
    return () => {
      document.removeEventListener("click", onDoc);
    };
  }, []);

  const run = (action: () => void) => () => {
    if (ref.current !== null) ref.current.open = false;
    action();
  };

  return (
    <details class="panel-menu" ref={ref}>
      <summary title={nl.panelMenu} aria-label={nl.panelMenu}>
        ⋮
      </summary>
      <div class="panel-menu-list" role="menu">
        <button type="button" role="menuitem" onClick={run(onExportCsv)}>
          {nl.exportCsv}
        </button>
        {onSavePng !== undefined && (
          <button type="button" role="menuitem" onClick={run(onSavePng)}>
            {nl.savePng}
          </button>
        )}
      </div>
    </details>
  );
}
