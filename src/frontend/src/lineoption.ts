/** Builds the ECharts option of a line panel from the panel config and /api/series data. */
import type { EChartsCoreOption } from "echarts/core";

import type { BucketPoint, LinePanelConfig, RawPoint, SeriesResponse } from "./api";
import { PALETTE } from "./charts";
import { formatAxisTick, formatDateTime } from "./format";
import type { Theme } from "./theme";

export interface LineOptionInput {
  panel: LinePanelConfig;
  data: SeriesResponse | null;
  from: number;
  to: number;
  timeZone: string;
  theme: Theme;
  /** Legend state kept across refreshes: series name → shown. */
  legendSelected: Record<string, boolean>;
  /** Show the ECharts legend in the canvas (only for the PNG export; the page uses an HTML legend). */
  showLegend?: boolean;
  /** One-finger/mouse drag pans the chart (touch screens). Otherwise a mouse drag selects a range. */
  panOnDrag: boolean;
}

/** Plot area top: room for the y-axis name, or for the canvas legend in the PNG export. */
export const GRID_TOP = 28;
const GRID_TOP_WITH_LEGEND = 56;

const axisNumber = new Intl.NumberFormat("nl-NL", { maximumFractionDigits: 4 });

/**
 * The point that holds at time `ts` (unix s): the last point at or before it.
 * Raw data is drawn as steps that hold until the next point, and a bucket starts at its
 * timestamp, so this matches what the chart shows. Null before the first point.
 */
export function pointAt<P extends RawPoint | BucketPoint>(points: P[], ts: number): P | null {
  let lo = 0;
  let hi = points.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const p = points[mid];
    if (p !== undefined && p[0] <= ts) {
      found = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return found < 0 ? null : (points[found] ?? null);
}

export function sensorColor(panel: LinePanelConfig, index: number): string {
  return panel.sensors[index]?.color ?? PALETTE[index % PALETTE.length] ?? "#1e88e5";
}

export function buildLineOption(input: LineOptionInput): EChartsCoreOption {
  const { panel, data, from, to, timeZone, theme } = input;
  const bucketed = data?.resolution === "bucket";
  const showBand = bucketed && panel.show_band;
  const text = theme === "dark" ? "#c9cdd3" : "#444";
  const grid = theme === "dark" ? "#333a44" : "#e4e6ea";
  const span = to - from;
  const series: object[] = [];
  const names: string[] = [];
  const unit = data?.series[0]?.unit ?? null;

  (data?.series ?? []).forEach((s, i) => {
    const index = panel.sensors.findIndex((p) => p.key === s.key);
    const color = sensorColor(panel, index < 0 ? i : index);
    names.push(s.name);
    series.push({
      id: `m:${s.key}`,
      name: s.name,
      type: "line",
      color,
      showSymbol: false,
      symbol: "none",
      step: bucketed ? false : "end",
      connectNulls: false,
      lineStyle: { width: 1.5 },
      emphasis: { disabled: true },
      data: s.points.map((p) => [p[0] * 1000, p[1]]),
      z: 3,
    });
    if (showBand) {
      // Stacked pair: invisible lower edge (min) + filled area of height max − min.
      const stack = `band:${s.key}`;
      const common = {
        name: s.name,
        type: "line",
        stack,
        stackStrategy: "all",
        showSymbol: false,
        symbol: "none",
        connectNulls: false,
        silent: true,
        emphasis: { disabled: true },
        lineStyle: { opacity: 0 },
        color,
        z: 2,
      };
      series.push({
        ...common,
        id: `lo:${s.key}`,
        data: s.points.map((p) => [p[0] * 1000, p[2] ?? null]),
      });
      series.push({
        ...common,
        id: `hi:${s.key}`,
        areaStyle: { color, opacity: 0.18 },
        data: s.points.map((p) => {
          const lo = p[2];
          const hi = p[3];
          return [p[0] * 1000, lo == null || hi == null ? null : hi - lo];
        }),
      });
    }
  });

  if (panel.reference_lines.length > 0) {
    series.push({
      id: "ref",
      type: "line",
      data: [],
      silent: true,
      markLine: {
        symbol: "none",
        silent: true,
        animation: false,
        data: panel.reference_lines.map((r) => ({
          yAxis: r.value,
          lineStyle: { type: "dashed", color: r.color ?? (theme === "dark" ? "#aaa" : "#777") },
          label: { formatter: r.label, position: "insideEndTop", color: text },
        })),
      },
    });
  }

  // Soft y-range: the axis includes the soft bounds and grows (to whole units) past them.
  const softMin = panel.y_soft_min;
  const softMax = panel.y_soft_max;

  return {
    backgroundColor: "transparent",
    animation: false,
    grid: { left: 8, right: 16, top: input.showLegend === true ? GRID_TOP_WITH_LEGEND : GRID_TOP, bottom: 8 },
    legend: {
      // Kept (hidden) so legend toggling works; the page shows its own legend with values.
      show: input.showLegend === true,
      data: names,
      selected: input.legendSelected,
      top: 0,
      left: 0,
      type: "plain",
      textStyle: { color: text },
    },
    xAxis: {
      type: "time",
      min: from * 1000,
      max: to * 1000,
      axisLabel: {
        color: text,
        hideOverlap: true,
        formatter: (v: number) => formatAxisTick(v / 1000, span, timeZone),
      },
      axisLine: { lineStyle: { color: grid } },
      splitLine: { show: false },
      // The synced crosshair; values go in the legend. It follows the pointer without
      // snapping to points, so all panels show the same time whatever points they have.
      axisPointer: {
        show: true,
        type: "line",
        snap: false,
        triggerTooltip: false,
        animation: false,
        label: {
          show: true,
          formatter: (p: { value: number }) => formatDateTime(p.value / 1000, timeZone),
        },
      },
    },
    yAxis: {
      type: "value",
      scale: true,
      name: unit ?? "",
      nameTextStyle: { color: text, align: "left" },
      nameGap: 10,
      ...(softMin === null
        ? {}
        : { min: (e: { min: number }) => (e.min < softMin ? Math.floor(e.min) : softMin) }),
      ...(softMax === null
        ? {}
        : { max: (e: { max: number }) => (e.max > softMax ? Math.ceil(e.max) : softMax) }),
      axisLabel: { color: text, formatter: (v: number) => axisNumber.format(v) },
      splitLine: { lineStyle: { color: grid } },
    },
    dataZoom: [
      {
        type: "inside",
        xAxisIndex: 0,
        filterMode: "none",
        start: 0,
        end: 100,
        zoomOnMouseWheel: true,
        moveOnMouseMove: input.panOnDrag,
        moveOnMouseWheel: false,
      },
    ],
    series,
  };
}
