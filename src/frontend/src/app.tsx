import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";

import {
  type ConfigResponse,
  type DashboardsFile,
  fetchDashboards,
  fetchMeetpunten,
  fetchSettings,
  fetchStatus,
  type MeetpuntConfig,
  type MeetpuntenResponse,
  saveConfig,
  type SaveError,
  type SettingsResponse,
  type Status,
} from "./api";
import { addDashboard, DashboardEditor, finalizeDraft } from "./components/DashboardEditor";
import { DashboardView } from "./components/DashboardView";
import { HelpPage } from "./components/HelpPage";
import { asSaveError, SaveErrorDialog } from "./components/SaveErrorDialog";
import { problemCount, SensorsPage } from "./components/SensorsPage";
import { SettingsPage } from "./components/SettingsPage";
import { StatusPage } from "./components/StatusPage";
import { TimePicker } from "./components/TimePicker";
import { browserTimeZone } from "./format";
import { formatHash, parseHash } from "./hashstate";
import { nl } from "./strings";
import { deviceTheme, storedTheme, storeTheme, type Theme } from "./theme";
import { DEFAULT_RANGE, type RangeSpec, resolveRange } from "./timerange";

const REFRESH_MS = 60_000;
const ZOOM_DEBOUNCE_MS = 300;
const nowSec = (): number => Math.floor(Date.now() / 1000);

interface Loaded {
  status: Status;
  dashboards: ConfigResponse<DashboardsFile>;
  settings: SettingsResponse;
  meetpunten: MeetpuntenResponse;
}

/** Dashboard edit mode: a draft of the whole dashboards file and the hash it was based on. */
interface Editing {
  draft: DashboardsFile;
  baseHash: string;
}

type Load = { kind: "loading" } | { kind: "ok"; data: Loaded } | { kind: "error" };

const PAGES = ["sensoren", "instellingen", "status", "uitleg"] as const;
const PAGE_LABELS: Record<(typeof PAGES)[number], string> = {
  sensoren: nl.menuSensors,
  instellingen: nl.menuSettings,
  status: nl.menuStatus,
  uitleg: nl.menuHelp,
};

function pageLabel(page: string): string {
  return (PAGES as readonly string[]).includes(page)
    ? PAGE_LABELS[page as (typeof PAGES)[number]]
    : page;
}

function errorText(e: unknown): string {
  return typeof e === "string" ? e : JSON.stringify(e);
}

const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);

export function App() {
  const initial = useMemo(() => parseHash(window.location.hash), []);
  const [page, setPage] = useState<string | null>(initial.page);
  const [dashId, setDashId] = useState<string | null>(initial.dashboard);
  const [range, setRange] = useState<RangeSpec>(initial.range ?? DEFAULT_RANGE);
  const [stack, setStack] = useState<RangeSpec[]>([]);
  const [now, setNow] = useState(nowSec);
  const [tick, setTick] = useState(0);
  const [refreshKey, setRefreshKey] = useState(0);
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [theme, setTheme] = useState<Theme>(() => storedTheme() ?? deviceTheme());
  const [configKey, setConfigKey] = useState(0);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<SaveError | null>(null);

  // ---- config + status (reloaded by the refresh button and after saves)
  useEffect(() => {
    Promise.all([fetchStatus(), fetchDashboards(), fetchSettings(), fetchMeetpunten()])
      .then(([status, dashboards, settings, meetpunten]) => {
        setLoad({ kind: "ok", data: { status, dashboards, settings, meetpunten } });
      })
      .catch(() => {
        setLoad((prev) => (prev.kind === "ok" ? prev : { kind: "error" }));
      });
  }, [refreshKey, configKey]);

  const reloadConfig = (): void => {
    setConfigKey((k) => k + 1);
  };

  // Meetpunten health for the menu badge, every auto-refresh tick.
  useEffect(() => {
    if (tick === 0) return;
    fetchMeetpunten()
      .then((meetpunten) => {
        setLoad((prev) => (prev.kind === "ok" ? { kind: "ok", data: { ...prev.data, meetpunten } } : prev));
      })
      .catch(() => {
        // Keep the last known health.
      });
  }, [tick]);

  const data = load.kind === "ok" ? load.data : null;
  const timeZone = data?.status.time_zone ?? browserTimeZone();
  const seasons = useMemo(() => data?.settings.config.seasons ?? [], [data]);
  const dashboards = editing?.draft.dashboards ?? data?.dashboards.config.dashboards ?? [];
  const effectiveId =
    (dashId !== null && dashboards.some((d) => d.id === dashId) ? dashId : null) ??
    (editing === null ? data?.dashboards.config.default : editing.draft.default) ??
    dashboards[0]?.id ??
    null;
  const dashboard = dashboards.find((d) => d.id === effectiveId);
  const resolved = resolveRange(range, now, timeZone, seasons);
  const meetpuntList = useMemo(() => data?.meetpunten.config.meetpunten ?? [], [data]);
  const meetpunten = useMemo(
    () => new Map<string, MeetpuntConfig>(meetpuntList.map((m) => [m.key, m])),
    [meetpuntList],
  );
  const problems = problemCount(data?.meetpunten.health);

  // ---- URL hash (spec §6.1)
  useEffect(() => {
    const hash = formatHash({ page, dashboard: effectiveId, range });
    if (hash !== window.location.hash) {
      window.history.replaceState(null, "", hash);
    }
  }, [page, effectiveId, range]);

  useEffect(() => {
    const onHash = (): void => {
      const h = parseHash(window.location.hash);
      setPage(h.page);
      if (h.dashboard !== null) setDashId(h.dashboard);
      if (h.range !== null) setRange(h.range);
    };
    window.addEventListener("hashchange", onHash);
    return () => {
      window.removeEventListener("hashchange", onHash);
    };
  }, []);

  // ---- theme (spec N6)
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = (): void => {
      if (storedTheme() === null) setTheme(deviceTheme());
    };
    mq.addEventListener("change", onChange);
    return () => {
      mq.removeEventListener("change", onChange);
    };
  }, []);

  const toggleTheme = (): void => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    storeTheme(next);
    setTheme(next);
  };

  // ---- auto-refresh: every 60 s while visible; the range moves only when it ends at now
  const liveRef = useRef(false);
  liveRef.current = resolved?.live ?? false;
  const lastRefresh = useRef(Date.now());

  useEffect(() => {
    const refresh = (): void => {
      lastRefresh.current = Date.now();
      setTick((t) => t + 1);
      if (liveRef.current) setNow(nowSec());
    };
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, REFRESH_MS);
    const onVisible = (): void => {
      if (document.visibilityState === "visible" && Date.now() - lastRefresh.current >= REFRESH_MS) {
        refresh();
      }
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  const refreshNow = (): void => {
    lastRefresh.current = Date.now();
    setNow(nowSec());
    setTick((t) => t + 1);
    setRefreshKey((k) => k + 1);
  };

  // ---- range changes: picker, zoom (debounced) and zoom out
  const rangeRef = useRef(range);
  rangeRef.current = range;
  const resolvedRef = useRef(resolved);
  resolvedRef.current = resolved;
  const zoomTimer = useRef<number | undefined>(undefined);

  const pickRange = (spec: RangeSpec): void => {
    window.clearTimeout(zoomTimer.current);
    setStack([]);
    setNow(nowSec());
    setRange(spec);
  };

  const onZoom = useCallback((from: number, to: number): void => {
    window.clearTimeout(zoomTimer.current);
    zoomTimer.current = window.setTimeout(() => {
      const cur = resolvedRef.current;
      const f = Math.floor(from);
      const t = Math.ceil(to);
      if (t <= f || (cur !== null && Math.abs(cur.from - f) < 1 && Math.abs(cur.to - t) < 1)) return;
      const previous = rangeRef.current;
      setStack((s) => [...s, previous]);
      setRange({ kind: "custom", from: f, to: t });
    }, ZOOM_DEBOUNCE_MS);
  }, []);

  const zoomOut = (): void => {
    const previous = stack[stack.length - 1];
    if (previous === undefined) return;
    setStack(stack.slice(0, -1));
    setNow(nowSec());
    setRange(previous);
  };

  // ---- dashboard edit mode (spec §6.3)
  const startEditing = (create: boolean): void => {
    if (data === null) return;
    let draft = data.dashboards.config;
    if (create) {
      const [next, id] = addDashboard(draft);
      draft = next;
      setDashId(id);
    }
    setPage(null);
    setEditing({ draft, baseHash: data.dashboards.hash });
  };
  const dirty = editing !== null && data !== null && !same(editing.draft, data.dashboards.config);
  const cancelEditing = (): void => {
    if (dirty && !window.confirm(nl.confirmDiscard)) return;
    setEditing(null);
  };
  const saveEditing = (): void => {
    if (editing === null) return;
    setSaving(true);
    saveConfig("dashboards", editing.baseHash, finalizeDraft(editing.draft))
      .then(() => {
        setEditing(null);
        reloadConfig();
      })
      .catch((err: unknown) => {
        setSaveError(asSaveError(err));
      })
      .finally(() => {
        setSaving(false);
      });
  };
  /** 409 dialog: discard every local edit and load the files again. */
  const reloadAfterConflict = (): void => {
    setSaveError(null);
    setEditing(null);
    reloadConfig();
  };
  const onSaveError = (err: SaveError): void => {
    setSaveError(err);
  };

  // ---- render
  const topBar = (
    <header class="topbar">
      <h1 class="brand">{nl.appTitle}</h1>
      {dashboards.length > 0 && (
        <select
          aria-label={nl.dashboardLabel}
          value={effectiveId ?? ""}
          onChange={(e) => {
            setPage(null);
            setDashId(e.currentTarget.value);
          }}
        >
          {dashboards.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name}
            </option>
          ))}
        </select>
      )}
      <TimePicker
        range={range}
        resolved={resolved}
        seasons={seasons}
        timeZone={timeZone}
        now={now}
        onChange={pickRange}
      />
      <button type="button" onClick={zoomOut} disabled={stack.length === 0} title={nl.zoomOut}>
        {nl.zoomOut}
      </button>
      {page === null && editing === null && dashboards.length > 0 && (
        <button
          type="button"
          onClick={() => {
            startEditing(false);
          }}
        >
          {nl.editMode}
        </button>
      )}
      <span class="spacer" />
      <button type="button" onClick={refreshNow} title={nl.refresh} aria-label={nl.refresh}>
        ⟳
      </button>
      <button
        type="button"
        onClick={toggleTheme}
        title={theme === "dark" ? nl.themeToLight : nl.themeToDark}
        aria-label={theme === "dark" ? nl.themeToLight : nl.themeToDark}
      >
        {theme === "dark" ? "☀" : "☾"}
      </button>
      <details class="menu">
        <summary>
          {nl.menu}
          {problems > 0 && (
            <span class="count" title={nl.menuProblems(problems)}>
              {problems}
            </span>
          )}
        </summary>
        <nav>
          {PAGES.map((p) => (
            <a
              key={p}
              href={`#p=${p}`}
              onClick={(e) => {
                e.currentTarget.closest("details")?.removeAttribute("open");
              }}
            >
              {PAGE_LABELS[p]}
              {p === "sensoren" && problems > 0 && (
                <span class="count" title={nl.menuProblems(problems)}>
                  {problems}
                </span>
              )}
            </a>
          ))}
        </nav>
      </details>
    </header>
  );

  let body;
  if (load.kind === "loading") {
    body = <p class="note">{nl.loading}</p>;
  } else if (load.kind === "error" || data === null) {
    body = (
      <p class="note" role="alert">
        {nl.statusError}
      </p>
    );
  } else if (page !== null) {
    let content;
    if (page === "sensoren") {
      content = (
        <SensorsPage
          data={data.meetpunten}
          presets={data.settings.config.presets}
          ignored={data.status.ignored ?? {}}
          timeZone={timeZone}
          tick={tick}
          onSaved={reloadConfig}
          onError={onSaveError}
        />
      );
    } else if (page === "instellingen") {
      content = (
        <SettingsPage data={data.settings} meetpunten={meetpuntList} onSaved={reloadConfig} onError={onSaveError} />
      );
    } else if (page === "status") {
      content = (
        <StatusPage status={data.status} meetpunten={meetpunten} timeZone={timeZone} onImported={reloadConfig} />
      );
    } else if (page === "uitleg") {
      content = <HelpPage />;
    } else {
      content = <p>{nl.comingSoon}</p>;
    }
    body = (
      <div class="page">
        <h2>{pageLabel(page)}</h2>
        {content}
        <a
          href="#"
          onClick={(e) => {
            e.preventDefault();
            setPage(null);
          }}
        >
          {nl.backToDashboard}
        </a>
      </div>
    );
  } else if (editing !== null && resolved !== null) {
    body = (
      <DashboardEditor
        draft={editing.draft}
        dashboardId={effectiveId}
        meetpunten={meetpuntList}
        meetpuntMap={meetpunten}
        dirty={dirty}
        saving={saving}
        onChange={(draft) => {
          setEditing({ ...editing, draft });
        }}
        onSelect={setDashId}
        onSave={saveEditing}
        onCancel={cancelEditing}
        from={resolved.from}
        to={resolved.to}
        timeZone={timeZone}
        theme={theme}
        tick={tick}
        refreshKey={refreshKey}
        onZoom={onZoom}
      />
    );
  } else if (dashboards.length === 0) {
    body = (
      <div class="empty">
        <p>{nl.noDashboards}</p>
        <button
          type="button"
          class="primary"
          onClick={() => {
            startEditing(true);
          }}
        >
          {nl.createDashboard}
        </button>
      </div>
    );
  } else if (dashboard === undefined) {
    body = <p class="note">{nl.unknownDashboard}</p>;
  } else if (resolved === null) {
    body = <p class="note">{nl.noSeason}</p>;
  } else {
    body = (
      <DashboardView
        dashboard={dashboard}
        meetpunten={meetpunten}
        from={resolved.from}
        to={resolved.to}
        timeZone={timeZone}
        theme={theme}
        tick={tick}
        refreshKey={refreshKey}
        onZoom={onZoom}
      />
    );
  }

  const configErrors =
    data === null ? [] : [...data.dashboards.errors, ...data.settings.errors, ...data.meetpunten.errors];

  return (
    <div class="app">
      {topBar}
      <main>
        {configErrors.length > 0 && (
          <div class="errors" role="alert">
            <p>{nl.configErrors}</p>
            <ul>
              {configErrors.map((e, i) => (
                <li key={i}>{errorText(e)}</li>
              ))}
            </ul>
          </div>
        )}
        {body}
      </main>
      <SaveErrorDialog
        error={saveError}
        onReload={reloadAfterConflict}
        onClose={() => {
          setSaveError(null);
        }}
      />
    </div>
  );
}
