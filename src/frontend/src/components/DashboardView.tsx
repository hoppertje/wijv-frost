import type { JSX } from "preact";

import type { DashboardConfig, MeetpuntConfig, PanelConfig } from "../api";
import type { Theme } from "../theme";
import { LinePanel } from "./LinePanel";
import { StatPanel } from "./StatPanel";

interface Props {
  dashboard: DashboardConfig;
  meetpunten: ReadonlyMap<string, MeetpuntConfig>;
  from: number;
  to: number;
  timeZone: string;
  theme: Theme;
  tick: number;
  refreshKey: number;
  onZoom: (from: number, to: number) => void;
  /** Edit mode: wraps each rendered panel (edit controls around it); the result is the grid item. */
  wrap?: (panel: PanelConfig, index: number, node: JSX.Element) => JSX.Element;
}

export function DashboardView(props: Props) {
  const { dashboard, meetpunten, from, to, timeZone, theme, tick, refreshKey, onZoom, wrap } = props;
  return (
    <div class="grid">
      {dashboard.panels.map((panel, index) => {
        const node =
        panel.type === "line" ? (
          <LinePanel
            key={`${dashboard.id}/${panel.id}`}
            dashboardId={dashboard.id}
            panel={panel}
            from={from}
            to={to}
            timeZone={timeZone}
            theme={theme}
            refreshKey={refreshKey}
            onZoom={onZoom}
          />
        ) : (
          <StatPanel
            key={`${dashboard.id}/${panel.id}`}
            dashboardId={dashboard.id}
            panel={panel}
            meetpunt={meetpunten.get(panel.sensor)}
            from={from}
            to={to}
            tick={tick}
            refreshKey={refreshKey}
          />
        );
        return wrap === undefined ? node : wrap(panel, index, node);
      })}
    </div>
  );
}
