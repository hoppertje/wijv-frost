import { useEffect, useState } from "preact/hooks";

import { type Current, fetchCurrent, fetchSeries, type MeetpuntConfig, type StatPanelConfig } from "../api";
import { exportCsv, exportCsvUrl } from "../export";
import { formatAge, formatNumber } from "../format";
import { nl } from "../strings";
import { PanelMenu } from "./PanelMenu";

interface Props {
  dashboardId: string;
  panel: StatPanelConfig;
  meetpunt: MeetpuntConfig | undefined;
  from: number;
  to: number;
  /** Changes every auto-refresh tick and on the refresh button. */
  tick: number;
  refreshKey: number;
}

interface MinMax {
  min: number | null;
  max: number | null;
}

export function StatPanel({ dashboardId, panel, meetpunt, from, to, tick, refreshKey }: Props) {
  const [current, setCurrent] = useState<Current | null>(null);
  const [failed, setFailed] = useState(false);
  const [range, setRange] = useState<MinMax | null>(null);

  useEffect(() => {
    let alive = true;
    fetchCurrent([panel.sensor])
      .then((list) => {
        if (!alive) return;
        setCurrent(list[0] ?? null);
        setFailed(false);
      })
      .catch(() => {
        if (alive) setFailed(true);
      });
    return () => {
      alive = false;
    };
  }, [panel.sensor, tick, refreshKey]);

  useEffect(() => {
    if (!panel.show_range_min_max) {
      setRange(null);
      return;
    }
    const ctrl = new AbortController();
    fetchSeries([panel.sensor], from, to, ctrl.signal)
      .then((data) => {
        let min: number | null = null;
        let max: number | null = null;
        for (const p of data.series[0]?.points ?? []) {
          // Raw: [ts, value]; bucketed: [ts, mean, min, max].
          const lo = p.length === 4 ? p[2] : p[1];
          const hi = p.length === 4 ? p[3] : p[1];
          if (lo != null && (min === null || lo < min)) min = lo;
          if (hi != null && (max === null || hi > max)) max = hi;
        }
        setRange({ min, max });
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setRange(null);
      });
    return () => {
      ctrl.abort();
    };
  }, [panel.sensor, panel.show_range_min_max, from, to, refreshKey]);

  const decimals = meetpunt?.decimals ?? 2;
  const unit = meetpunt?.unit ?? "";
  const ok = current?.state === "ok" && current.value !== null;
  const now = Date.now() / 1000;
  const value = current?.value ?? null;

  return (
    <section class={`panel panel-${panel.width} stat ${ok ? "" : "stat-off"}`}>
      <header class="panel-head">
        <h2>{panel.title === "" ? (meetpunt?.name ?? panel.sensor) : panel.title}</h2>
        {/* No PNG for stat panels: there is no chart; the backend chooses the CSV grid. */}
        <PanelMenu
          onExportCsv={() => {
            exportCsv(
              exportCsvUrl({ dashboard: dashboardId, panel: panel.id, from, to }, [panel.sensor]),
              nl.exportError,
            );
          }}
        />
      </header>
      <div class="stat-body">
        <div class="stat-value">
          {value === null ? "–" : formatNumber(value, decimals)}
          <span class="stat-unit">{unit}</span>
        </div>
        <div class="stat-age">
          {failed && nl.loadError}
          {!failed && current !== null && !ok && nl.unavailable}
          {!failed && ok && current.ts !== null && formatAge(current.ts, now)}
        </div>
        {range !== null && (
          <div class="stat-range">
            {nl.rangeMin} {range.min === null ? "–" : formatNumber(range.min, decimals)}
            {"  ·  "}
            {nl.rangeMax} {range.max === null ? "–" : formatNumber(range.max, decimals)}
          </div>
        )}
      </div>
    </section>
  );
}
