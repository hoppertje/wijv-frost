/** ECharts with only the parts the dashboard uses, to keep the bundle small. */
import { LineChart } from "echarts/charts";
import {
  DataZoomInsideComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";

echarts.use([
  LineChart,
  GridComponent,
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
const hoverCharts = new Set<echarts.ECharts>();

/**
 * Draw the crosshair of `c` at the hovered time, if there is one. Also needed after a
 * setOption with `notMerge`, which drops the crosshair.
 */
export function drawCrosshair(c: echarts.ECharts): void {
  if (hoverTs === null || c.isDisposed()) return;
  const value = hoverTs * 1000;
  // Out of the group meanwhile: ECharts would pass this on to the other charts and hide
  // their crosshair (it ignores `escapeConnect` for this action).
  const { group } = c;
  c.group = "";
  try {
    c.dispatchAction({
      type: "updateAxisPointer",
      // ECharts needs a point inside the plot area; the exact time is in axesInfo.
      x: c.convertToPixel({ xAxisIndex: 0 }, value),
      y: c.getHeight() / 2,
      axesInfo: [{ axisDim: "x", axisIndex: 0, value }],
    });
  } finally {
    c.group = group;
  }
}

/**
 * Let `c` set the hovered time while the pointer is on it, and show the crosshair of the
 * other charts at that time. Returns the cleanup. Call before the first setOption, so
 * that the pointer handler here runs before ECharts' own.
 *
 * ECharts' own group sync finds the crosshair position from a data point, not from the
 * time, so it hides the crosshair of the other charts. Their events must not replace the
 * hovered time, and their crosshair is drawn once that sync is done (the microtask).
 */
export function trackHover(c: echarts.ECharts): () => void {
  hoverCharts.add(c);
  const leave = (): void => {
    if (hoverSource !== c) return;
    hoverSource = null;
    setHoverTime(null);
  };
  c.getZr().on("mousemove", () => {
    hoverSource = c;
  });
  c.getZr().on("globalout", leave);
  c.on("updateAxisPointer", (e) => {
    if (hoverSource !== c) return;
    const x = (e as AxisPointerEvent).axesInfo?.find((a) => a.axisDim === "x")?.value;
    setHoverTime(x === undefined ? null : x / 1000);
    queueMicrotask(() => {
      if (hoverSource !== c) return;
      for (const other of hoverCharts) if (other !== c) drawCrosshair(other);
    });
  });
  return () => {
    hoverCharts.delete(c);
    leave();
  };
}

export { echarts };
