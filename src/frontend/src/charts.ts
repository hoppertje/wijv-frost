/** ECharts with only the parts the dashboard uses, to keep the bundle small. */
import { LineChart } from "echarts/charts";
import {
  DataZoomInsideComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";

echarts.use([
  LineChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomInsideComponent,
  MarkLineComponent,
  CanvasRenderer,
]);

/** All line panels share this group: synced crosshair and zoom. */
export const CHART_GROUP = "wijv_dashboard";
echarts.connect(CHART_GROUP);

/** Automatic series colours (readable on light and dark backgrounds). */
export const PALETTE = [
  "#1e88e5",
  "#e53935",
  "#43a047",
  "#fb8c00",
  "#8e24aa",
  "#00acc1",
  "#6d4c41",
  "#d81b60",
  "#7cb342",
  "#5e35b1",
];

/**
 * Hovered time (unix s) of the shared crosshair, or null when the mouse is off the charts.
 * Every line panel shows the values at this time in its legend.
 */
type HoverListener = (ts: number | null) => void;
const hoverListeners = new Set<HoverListener>();
let hoverTs: number | null = null;

export function setHoverTime(ts: number | null): void {
  if (ts === hoverTs) return;
  hoverTs = ts;
  for (const l of hoverListeners) l(ts);
}

export function subscribeHoverTime(listener: HoverListener): () => void {
  hoverListeners.add(listener);
  return () => {
    hoverListeners.delete(listener);
  };
}

export { echarts };
