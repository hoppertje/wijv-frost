import { useState } from "preact/hooks";

import type { DashboardConfig, DashboardsFile, MeetpuntConfig, PanelConfig, Width } from "../api";
import { movePanel, nextPanelId, slugify } from "../editing";
import { nl } from "../strings";
import type { Theme } from "../theme";
import { DashboardView } from "./DashboardView";
import { PanelEditor } from "./PanelEditor";

const WIDTHS: readonly Width[] = ["full", "half", "third"];

/** A new, empty dashboard added to the draft; becomes the default if there is none. */
export function addDashboard(draft: DashboardsFile): [DashboardsFile, string] {
  const id = slugify(nl.newDashboardName, new Set(draft.dashboards.map((d) => d.id)));
  const dashboard: DashboardConfig = { id, name: nl.newDashboardName, panels: [] };
  return [{ ...draft, default: draft.default ?? id, dashboards: [...draft.dashboards, dashboard] }, id];
}

/** The draft as it is saved: the default always points at an existing dashboard. */
export function finalizeDraft(draft: DashboardsFile): DashboardsFile {
  const ids = draft.dashboards.map((d) => d.id);
  const def = draft.default !== null && ids.includes(draft.default) ? draft.default : (ids[0] ?? null);
  return { ...draft, default: def };
}

interface Props {
  draft: DashboardsFile;
  dashboardId: string | null;
  meetpunten: readonly MeetpuntConfig[];
  meetpuntMap: ReadonlyMap<string, MeetpuntConfig>;
  dirty: boolean;
  saving: boolean;
  onChange: (draft: DashboardsFile) => void;
  onSelect: (id: string | null) => void;
  onSave: () => void;
  onCancel: () => void;
  from: number;
  to: number;
  timeZone: string;
  theme: Theme;
  tick: number;
  refreshKey: number;
  onZoom: (from: number, to: number) => void;
}

/** Dashboard edit mode (spec §6.3): everything changes a draft; Opslaan writes it at once. */
export function DashboardEditor(props: Props) {
  const { draft, dashboardId, meetpunten, onChange, onSelect } = props;
  const [open, setOpen] = useState<string | null>(null);
  const dashboard = draft.dashboards.find((d) => d.id === dashboardId);

  const updateDashboard = (patch: Partial<DashboardConfig>): void => {
    if (dashboard === undefined) return;
    onChange({
      ...draft,
      dashboards: draft.dashboards.map((d) => (d.id === dashboard.id ? { ...d, ...patch } : d)),
    });
  };
  const setPanels = (panels: PanelConfig[]): void => {
    updateDashboard({ panels });
  };

  const addPanel = (type: "line" | "stat"): void => {
    if (dashboard === undefined) return;
    const id = nextPanelId(dashboard);
    const panel: PanelConfig =
      type === "line"
        ? {
            id,
            type: "line",
            title: nl.newLineTitle,
            width: "full",
            sensors: [],
            y_soft_min: null,
            y_soft_max: null,
            reference_lines: [],
            show_band: true,
          }
        : {
            id,
            type: "stat",
            title: nl.newStatTitle,
            width: "third",
            sensor: meetpunten[0]?.key ?? "",
            show_range_min_max: false,
          };
    setPanels([...dashboard.panels, panel]);
    setOpen(id);
  };

  const toolbar = (
    <div class="edit-toolbar">
      {dashboard !== undefined && (
        <>
          <label class="field">
            <span>{nl.dashboardName}</span>
            <input
              type="text"
              value={dashboard.name}
              onInput={(e) => {
                updateDashboard({ name: e.currentTarget.value });
              }}
            />
          </label>
          <label class="inline">
            <input
              type="checkbox"
              checked={draft.default === dashboard.id}
              onChange={(e) => {
                if (e.currentTarget.checked) onChange({ ...draft, default: dashboard.id });
              }}
            />
            {nl.isDefault}
          </label>
          <button
            type="button"
            onClick={() => {
              addPanel("line");
            }}
          >
            {nl.addLinePanel}
          </button>
          <button
            type="button"
            disabled={meetpunten.length === 0}
            onClick={() => {
              addPanel("stat");
            }}
          >
            {nl.addStatPanel}
          </button>
          <button
            type="button"
            class="danger"
            onClick={() => {
              if (!window.confirm(nl.confirmDeleteDashboard(dashboard.name))) return;
              const rest = draft.dashboards.filter((d) => d.id !== dashboard.id);
              onChange({ ...draft, default: draft.default === dashboard.id ? (rest[0]?.id ?? null) : draft.default, dashboards: rest });
              onSelect(rest[0]?.id ?? null);
            }}
          >
            {nl.deleteDashboard}
          </button>
        </>
      )}
      <button
        type="button"
        onClick={() => {
          const [next, id] = addDashboard(draft);
          onChange(next);
          onSelect(id);
        }}
      >
        {nl.newDashboard}
      </button>
      <span class="spacer" />
      {props.dirty && <span class="note">{nl.unsavedChanges}</span>}
      <button type="button" onClick={props.onCancel} disabled={props.saving}>
        {nl.cancel}
      </button>
      <button type="button" class="primary" onClick={props.onSave} disabled={props.saving}>
        {props.saving ? nl.saving : nl.save}
      </button>
    </div>
  );

  if (dashboard === undefined) {
    return (
      <div class="editing">
        {toolbar}
        <p class="note">{nl.noDashboardsEdit}</p>
      </div>
    );
  }

  const panels = dashboard.panels;
  return (
    <div class="editing">
      {toolbar}
      {panels.length === 0 && <p class="note">{nl.noPanels}</p>}
      <DashboardView
        dashboard={dashboard}
        meetpunten={props.meetpuntMap}
        from={props.from}
        to={props.to}
        timeZone={props.timeZone}
        theme={props.theme}
        tick={props.tick}
        refreshKey={props.refreshKey}
        onZoom={props.onZoom}
        wrap={(panel, index, node) => {
          const isOpen = open === panel.id;
          return (
            <div key={`${dashboard.id}/${panel.id}`} class={`edit-item panel-${isOpen ? "full" : panel.width}`}>
              <div class="edit-bar">
                <button
                  type="button"
                  title={nl.moveUp}
                  aria-label={nl.moveUp}
                  disabled={index === 0}
                  onClick={() => {
                    setPanels(movePanel(panels, index, -1));
                  }}
                >
                  ▲
                </button>
                <button
                  type="button"
                  title={nl.moveDown}
                  aria-label={nl.moveDown}
                  disabled={index === panels.length - 1}
                  onClick={() => {
                    setPanels(movePanel(panels, index, 1));
                  }}
                >
                  ▼
                </button>
                <select
                  aria-label={nl.width}
                  value={panel.width}
                  onChange={(e) => {
                    const width = e.currentTarget.value as Width;
                    setPanels(panels.map((p) => (p.id === panel.id ? { ...p, width } : p)));
                  }}
                >
                  {WIDTHS.map((w) => (
                    <option key={w} value={w}>
                      {nl.widths[w]}
                    </option>
                  ))}
                </select>
                <span class="spacer" />
                <button
                  type="button"
                  class={isOpen ? "primary" : ""}
                  onClick={() => {
                    setOpen(isOpen ? null : panel.id);
                  }}
                >
                  {isOpen ? nl.close : nl.editPanel}
                </button>
                <button
                  type="button"
                  class="danger"
                  onClick={() => {
                    if (window.confirm(nl.confirmDeletePanel(panel.title || nl.untitled))) {
                      setPanels(panels.filter((p) => p.id !== panel.id));
                    }
                  }}
                >
                  {nl.deletePanel}
                </button>
              </div>
              {node}
              {isOpen && (
                <PanelEditor
                  panel={panel}
                  meetpunten={meetpunten}
                  onChange={(next) => {
                    setPanels(panels.map((p) => (p.id === panel.id ? next : p)));
                  }}
                />
              )}
            </div>
          );
        }}
      />
    </div>
  );
}
