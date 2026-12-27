import { useEffect, useRef, useState } from "preact/hooks";

import { fetchSeries, type LinePanelConfig, type SeriesResponse } from "../api";
import { CHART_GROUP, echarts, setHoverTime, subscribeHoverTime } from "../charts";
import { download, exportCsv, exportCsvUrl, exportFileName } from "../export";
import { formatNumber } from "../format";
import { buildLineOption, GRID_TOP, pointAt, sensorColor, type LineOptionInput } from "../lineoption";
import { nl } from "../strings";
import type { Theme } from "../theme";
import { PanelMenu } from "./PanelMenu";

interface Props {
  dashboardId: string;
  panel: LinePanelConfig;
  from: number;
  to: number;
  timeZone: string;
  theme: Theme;
  refreshKey: number;
  /** Zoom/pan in the chart: the new visible window in unix seconds. */
  onZoom: (from: number, to: number) => void;
}

type Load = { kind: "loading" } | { kind: "ok"; data: SeriesResponse } | { kind: "error"; message: string };

/** A mouse drag shorter than this (px) is a click, not a range selection. */
const MIN_SELECT_PX = 5;

/** Touch screens keep one-finger panning; with a mouse, dragging selects a range to zoom into. */
const panOnDrag = (): boolean => window.matchMedia("(pointer: coarse)").matches;

interface AxisPointerEvent {
  axesInfo?: { axisDim?: string; value?: number }[];
}

export function LinePanel({ dashboardId, panel, from, to, timeZone, theme, refreshKey, onZoom }: Props) {
  const el = useRef<HTMLDivElement>(null);
  const selEl = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const [legend, setLegend] = useState<Record<string, boolean>>({});
  const legendRef = useRef(legend);
  legendRef.current = legend;
  const [hover, setHover] = useState<number | null>(null);
  const zoomRef = useRef(onZoom);
  zoomRef.current = onZoom;
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const keys = panel.sensors.map((s) => s.key).join(",");

  // Data: refetch when sensors, range or refresh change; abort the previous request.
  useEffect(() => {
    if (keys === "") {
      setLoad({ kind: "ok", data: { resolution: "raw", bucket: null, series: [] } });
      return;
    }
    const ctrl = new AbortController();
    fetchSeries(keys.split(","), from, to, ctrl.signal)
      .then((data) => {
        setLoad({ kind: "ok", data });
      })
      .catch((err: unknown) => {
        if (ctrl.signal.aborted) return;
        setLoad({ kind: "error", message: err instanceof Error ? err.message : nl.loadError });
      });
    return () => {
      ctrl.abort();
    };
  }, [keys, from, to, refreshKey]);

  // Hovered time of the shared crosshair (any panel).
  useEffect(() => subscribeHoverTime(setHover), []);

  // Chart instance: one per theme.
  useEffect(() => {
    const node = el.current;
    if (node === null) return;
    const c = echarts.init(node, theme === "dark" ? "dark" : undefined);
    c.group = CHART_GROUP;
    chart.current = c;
    c.on("legendselectchanged", (e) => {
      setLegend({ ...(e as { selected: Record<string, boolean> }).selected });
    });
    c.on("datazoom", () => {
      const dz = zoomWindow(c);
      if (dz !== null) zoomRef.current(dz[0] / 1000, dz[1] / 1000);
    });
    c.on("updateAxisPointer", (e) => {
      const x = (e as AxisPointerEvent).axesInfo?.find((a) => a.axisDim === "x")?.value;
      setHoverTime(x === undefined ? null : x / 1000);
    });
    c.getZr().on("globalout", () => {
      setHoverTime(null);
    });

    // Mouse drag over the plot area: select a time range and zoom the page to it.
    const sel = selEl.current;
    const onPointerDown = (e: PointerEvent): void => {
      if (e.pointerType !== "mouse" || e.button !== 0 || sel === null) return;
      const rect = node.getBoundingClientRect();
      const x0 = e.clientX - rect.left;
      if (!c.containPixel("grid", [x0, e.clientY - rect.top])) return;
      const win = zoomWindow(c);
      if (win === null) return;
      const left = c.convertToPixel({ xAxisIndex: 0 }, win[0]);
      const right = c.convertToPixel({ xAxisIndex: 0 }, win[1]);
      const clamp = (x: number): number => Math.min(Math.max(x, left), right);
      let x1 = x0;
      const draw = (): void => {
        sel.style.left = `${String(Math.min(x0, x1))}px`;
        sel.style.width = `${String(Math.abs(x1 - x0))}px`;
        sel.style.display = "block";
      };
      const onMove = (ev: PointerEvent): void => {
        x1 = clamp(ev.clientX - rect.left);
        draw();
      };
      const onUp = (): void => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        sel.style.display = "none";
        if (Math.abs(x1 - x0) < MIN_SELECT_PX) return;
        const a = c.convertFromPixel({ xAxisIndex: 0 }, Math.min(x0, x1));
        const b = c.convertFromPixel({ xAxisIndex: 0 }, Math.max(x0, x1));
        // Zooms all panels at once (connected group); the "datazoom" event sets the page range.
        c.dispatchAction({ type: "dataZoom", startValue: a, endValue: b });
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    };
    node.addEventListener("pointerdown", onPointerDown);

    const ro = new ResizeObserver(() => {
      c.resize();
    });
    ro.observe(node);
    return () => {
      node.removeEventListener("pointerdown", onPointerDown);
      ro.disconnect();
      c.dispose();
      chart.current = null;
    };
  }, [theme]);

  const data = load.kind === "ok" ? load.data : null;
  const optionInput = (showLegend: boolean): LineOptionInput => ({
    panel,
    data,
    from,
    to,
    timeZone,
    theme,
    legendSelected: legendRef.current,
    showLegend,
    panOnDrag: panOnDrag(),
  });

  // Option: rebuilt whenever data, range or theme change.
  useEffect(() => {
    const c = chart.current;
    if (c === null) return;
    c.setOption(buildLineOption(optionInput(false)), { notMerge: true });
  }, [load, panel, from, to, timeZone, theme]);

  const empty = data !== null && data.series.every((s) => s.points.every((p) => p[1] === null));
  let resolution = "";
  if (data !== null) {
    resolution =
      data.resolution === "raw" || data.bucket === null
        ? nl.resolutionRaw
        : nl.resolutionBucket(data.bucket);
  }

  const target = { dashboard: dashboardId, panel: panel.id, from, to };
  const onExportCsv = (): void => {
    // The chart's current resolution; before the data is in, the backend chooses.
    const bucket = data === null ? undefined : (data.bucket ?? "raw");
    exportCsv(exportCsvUrl(target, keys === "" ? [] : keys.split(","), bucket), nl.exportError);
  };
  const savePng = (): void => {
    const c = chart.current;
    const node = el.current;
    if (c === null || node === null) return;
    const panelEl = node.closest(".panel") ?? node;
    const backgroundColor = getComputedStyle(panelEl).backgroundColor;
    // The page legend is HTML; draw the canvas legend just for the image.
    c.setOption(buildLineOption(optionInput(true)), { notMerge: true });
    const url = c.getDataURL({ type: "png", pixelRatio: 2, backgroundColor });
    c.setOption(buildLineOption(optionInput(false)), { notMerge: true });
    download(url, exportFileName(target, timeZone, "png"));
  };

  const toggle = (name: string): void => {
    chart.current?.dispatchAction({ type: "legendToggleSelect", name });
  };

  return (
    <section class={`panel panel-${panel.width}`}>
      <header class="panel-head">
        <h2>{panel.title}</h2>
        <span class="panel-tools">
          <span class="panel-meta">{load.kind === "loading" ? nl.loading : resolution}</span>
          <PanelMenu onExportCsv={onExportCsv} onSavePng={savePng} />
        </span>
      </header>
      {data !== null && data.series.length > 0 && (
        <ul class="chart-legend">
          {data.series.map((s, i) => {
            const index = panel.sensors.findIndex((p) => p.key === s.key);
            const color = sensorColor(panel, index < 0 ? i : index);
            const point = hover === null ? null : pointAt(s.points, hover);
            const mean = point?.[1];
            const unit = s.unit === null ? "" : ` ${s.unit}`;
            const off = legend[s.name] === false;
            return (
              <li key={s.key}>
                <button
                  type="button"
                  class={off ? "legend-item legend-off" : "legend-item"}
                  title={nl.legendToggle}
                  onClick={() => {
                    toggle(s.name);
                  }}
                >
                  <span class="legend-swatch" style={{ background: color }} />
                  <span>{s.name}</span>
                  {hover !== null && (
                    <span class="legend-value">
                      {mean == null ? "–" : formatNumber(mean, s.decimals) + unit}
                      {point !== null && point.length === 4 && point[2] != null && point[3] != null && (
                        <span class="legend-minmax">
                          {" "}
                          ({nl.legendMinMax(formatNumber(point[2], s.decimals), formatNumber(point[3], s.decimals))})
                        </span>
                      )}
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <div class="chart-wrap">
        <div class="chart" ref={el} />
        <div class="chart-select" ref={selEl} style={{ top: `${String(GRID_TOP)}px` }} />
        {load.kind === "error" && (
          <p class="chart-msg" role="alert">
            {nl.loadError}: {load.message}
          </p>
        )}
        {empty && <p class="chart-msg">{nl.noData}</p>}
      </div>
    </section>
  );
}

/** The chart's visible x window (ms), from its dataZoom. */
function zoomWindow(c: echarts.ECharts): [number, number] | null {
  const opt = c.getOption() as { dataZoom?: { startValue?: number; endValue?: number }[] };
  const dz = opt.dataZoom?.[0];
  if (dz?.startValue === undefined || dz.endValue === undefined) return null;
  return [dz.startValue, dz.endValue];
}
