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

interface AxisPointerEvent {
  axesInfo?: { axisDim?: string; value?: number }[];
}

/** The chart under the pointer: the only one that sets the hovered time. */
let hoverSource: echarts.ECharts | null = null;

/**
 * Let `c` set the hovered time while the pointer is on it. Call before the first setOption,
 * so that the pointer handler here runs before ECharts' own.
 *
 * ECharts repeats the crosshair on every chart in the group, and each one fires its own
 * event: snapped to its own points, or empty when it has no matching point. Those must not
 * replace the time of the chart that is really hovered.
 */
export function trackHover(c: echarts.ECharts): void {
  c.getZr().on("mousemove", () => {
    hoverSource = c;
  });
  c.getZr().on("globalout", () => {
    if (hoverSource !== c) return;
    hoverSource = null;
    setHoverTime(null);
  });
  c.on("updateAxisPointer", (e) => {
    if (hoverSource !== c) return;
    const x = (e as AxisPointerEvent).axesInfo?.find((a) => a.axisDim === "x")?.value;
    setHoverTime(x === undefined ? null : x / 1000);
  });
}

export { echarts };
