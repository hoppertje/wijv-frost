import { Fragment } from "preact";
import { useEffect, useMemo, useState } from "preact/hooks";

import {
  addMeetpunt,
  type Current,
  type DetailLevel,
  fetchCurrent,
  fetchEntities,
  type HaEntity,
  type Health,
  type HealthState,
  type MeetpuntConfig,
  type MeetpuntenResponse,
  replaceSensor,
  retireMeetpunt,
  saveConfig,
  type SaveError,
  type UnitPresets,
} from "../api";
import { groupBy, isRetired, rankSuggestions } from "../editing";
import { formatAge, formatDate, formatDateTime, formatNumber } from "../format";
import { LEVELS, withDetail } from "../presets";
import { nl } from "../strings";
import { MeetpuntEditor } from "./MeetpuntEditor";
import { asSaveError } from "./SaveErrorDialog";

/** Health states that count as a problem (menu badge, highlighted "Sensor vervangen"). */
export const PROBLEMS: readonly HealthState[] = ["not_found", "unavailable", "stale", "unlinked"];

export function problemCount(health: Record<string, Health> | undefined): number {
  return Object.values(health ?? {}).filter((h) => PROBLEMS.includes(h.state)).length;
}

const CURRENT_CHUNK = 50;

interface Props {
  data: MeetpuntenResponse;
  presets: readonly UnitPresets[];
  ignored: Record<string, number>;
  timeZone: string;
  tick: number;
  /** A save succeeded: reload the config. */
  onSaved: () => void;
  onError: (err: SaveError) => void;
}

type Mode = { kind: "list" } | { kind: "add" } | { kind: "detail" } | { kind: "edit"; key: string } | { kind: "replace"; key: string };

export function SensorsPage({ data, presets, ignored, timeZone, tick, onSaved, onError }: Props) {
  const [mode, setMode] = useState<Mode>({ kind: "list" });
  const [current, setCurrent] = useState<Map<string, Current>>(new Map());
  const meetpunten = data.config.meetpunten;
  const keys = meetpunten.map((m) => m.key).join(",");

  useEffect(() => {
    if (keys === "") return;
    const list = keys.split(",");
    const chunks: string[][] = [];
    for (let i = 0; i < list.length; i += CURRENT_CHUNK) chunks.push(list.slice(i, i + CURRENT_CHUNK));
    Promise.all(chunks.map((c) => fetchCurrent(c)))
      .then((parts) => {
        setCurrent(new Map(parts.flat().map((c) => [c.key, c])));
      })
      .catch(() => {
        // Values stay as they were; the list itself still works.
      });
    // data.hash: a save (e.g. "Buiten gebruik zetten") changes which values are current.
  }, [keys, tick, data.hash]);

  const done = (): void => {
    setMode({ kind: "list" });
    onSaved();
  };
  const fail = (err: unknown): void => {
    onError(asSaveError(err));
  };

  if (mode.kind === "add") {
    return (
      <div class="page-wide">
        <AddMeetpunt
          data={data}
          timeZone={timeZone}
          onCancel={() => {
            setMode({ kind: "list" });
          }}
          onDone={done}
          onError={fail}
        />
      </div>
    );
  }

  if (mode.kind === "detail") {
    return (
      <div class="page-wide">
        <BulkDetail
          meetpunten={meetpunten}
          onCancel={() => {
            setMode({ kind: "list" });
          }}
          onApply={(level, keys) => {
            const config = {
              ...data.config,
              meetpunten: meetpunten.map((m) => (keys.has(m.key) ? withDetail(m, level, presets) : m)),
            };
            saveConfig("meetpunten", data.hash, config).then(done, fail);
          }}
        />
      </div>
    );
  }

  const now = Date.now() / 1000;
  const retired = meetpunten.filter(isRetired);
  const groups = groupBy(
    meetpunten.filter((m) => !isRetired(m)),
    (m) => m.group,
  );
  const table = (list: MeetpuntConfig[]) => (
    <table class="sensor-table">
      <tbody>
        {list.map((m) => {
          const health = data.health[m.key] ?? { state: "ok", since: null };
          const cur = current.get(m.key);
          const problem = PROBLEMS.includes(health.state);
          const open = (mode.kind === "edit" || mode.kind === "replace") && mode.key === m.key;
          const linked = m.entities.some((p) => p.to === null);
          return (
            <Fragment key={m.key}>
              <tr class={open ? "open" : ""}>
                <td class="grow">{m.name}</td>
                <td class="num">
                  {cur?.value != null ? `${formatNumber(cur.value, m.decimals)} ${m.unit ?? ""}` : "–"}
                </td>
                <td class="note">{cur?.ts != null && cur.value !== null ? formatAge(cur.ts, now) : ""}</td>
                <td>
                  <HealthBadge health={health} timeZone={timeZone} />
                </td>
                <td class="actions">
                  <button
                    type="button"
                    onClick={() => {
                      setMode(open && mode.kind === "edit" ? { kind: "list" } : { kind: "edit", key: m.key });
                    }}
                  >
                    {nl.edit}
                  </button>
                  <button
                    type="button"
                    class={problem ? "primary" : ""}
                    onClick={() => {
                      setMode(open && mode.kind === "replace" ? { kind: "list" } : { kind: "replace", key: m.key });
                    }}
                  >
                    {linked ? nl.replaceSensor : isRetired(m) ? nl.reactivate : nl.linkSensor}
                  </button>
                </td>
              </tr>
              {open && (
                <tr class="form-row">
                  <td colSpan={5}>
                    {mode.kind === "edit" ? (
                      <MeetpuntEditor
                        meetpunt={m}
                        health={health.state}
                        presets={presets}
                        hasData={data.has_data[m.key] ?? false}
                        ignored={ignored[m.key] ?? 0}
                        timeZone={timeZone}
                        onCancel={() => {
                          setMode({ kind: "list" });
                        }}
                        onSave={(next) => {
                          const config = {
                            ...data.config,
                            meetpunten: meetpunten.map((x) => (x.key === m.key ? next : x)),
                          };
                          saveConfig("meetpunten", data.hash, config).then(done, fail);
                        }}
                        onRetire={() => {
                          retireMeetpunt(m.key, data.hash).then(done, fail);
                        }}
                        onRemove={() => {
                          const config = { ...data.config, meetpunten: meetpunten.filter((x) => x.key !== m.key) };
                          saveConfig("meetpunten", data.hash, config).then(done, fail);
                        }}
                      />
                    ) : (
                      <ReplaceSensor
                        meetpunt={m}
                        timeZone={timeZone}
                        onCancel={() => {
                          setMode({ kind: "list" });
                        }}
                        onPick={(entityId) => {
                          replaceSensor(m.key, data.hash, entityId).then(done, fail);
                        }}
                      />
                    )}
                  </td>
                </tr>
              )}
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
  return (
    <div class="page-wide">
      <div class="row">
        <button
          type="button"
          class="primary"
          onClick={() => {
            setMode({ kind: "add" });
          }}
        >
          {nl.addMeetpunt}
        </button>
        {meetpunten.length > 0 && (
          <button
            type="button"
            onClick={() => {
              setMode({ kind: "detail" });
            }}
          >
            {nl.setDetail}
          </button>
        )}
      </div>
      {meetpunten.length === 0 && <p class="note">{nl.noMeetpunten}</p>}
      {groups.map(([group, list]) => (
        <section key={group ?? ""} class="sensor-group">
          <h3>{group ?? nl.noGroup}</h3>
          {table(list)}
        </section>
      ))}
      {retired.length > 0 && (
        <details
          class="sensor-group"
          open={(mode.kind === "edit" || mode.kind === "replace") && retired.some((m) => m.key === mode.key)}
        >
          <summary>
            <h3>{nl.retiredSection(retired.length)}</h3>
          </summary>
          <p class="note">{nl.retiredHint}</p>
          {table(retired)}
        </details>
      )}
    </div>
  );
}

/** "Detailniveau instellen" (spec §6.4): one level for a selection of meetpunten. */
function BulkDetail(props: {
  meetpunten: readonly MeetpuntConfig[];
  onCancel: () => void;
  onApply: (level: DetailLevel, keys: Set<string>) => void;
}) {
  const [level, setLevel] = useState<DetailLevel>("normal");
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const toggle = (keys: readonly string[], on: boolean): void => {
    const next = new Set(chosen);
    for (const k of keys) {
      if (on) next.add(k);
      else next.delete(k);
    }
    setChosen(next);
  };
  const all = props.meetpunten.map((m) => m.key);
  const custom = props.meetpunten.filter((m) => chosen.has(m.key) && m.detail === "custom").length;
  return (
    <div class="editor bulk-detail">
      <h2>{nl.setDetail}</h2>
      <p class="note">{nl.setDetailIntro}</p>
      <label class="field">
        <span>{nl.detailLevel}</span>
        <select
          value={level}
          onChange={(e) => {
            setLevel(e.currentTarget.value as DetailLevel);
          }}
        >
          {LEVELS.map((l) => (
            <option key={l} value={l}>
              {nl.detail[l]}
            </option>
          ))}
        </select>
      </label>
      <div class="row">
        <button
          type="button"
          onClick={() => {
            toggle(all, true);
          }}
        >
          {nl.selectAll}
        </button>
        <button
          type="button"
          onClick={() => {
            toggle(all, false);
          }}
        >
          {nl.selectNone}
        </button>
      </div>
      {groupBy(props.meetpunten, (m) => m.group).map(([group, list]) => {
        const keys = list.map((m) => m.key);
        const allOn = keys.every((k) => chosen.has(k));
        return (
          <fieldset key={group ?? ""}>
            <legend>
              <label class="inline">
                <input
                  type="checkbox"
                  checked={allOn}
                  onChange={() => {
                    toggle(keys, !allOn);
                  }}
                />
                {group ?? nl.noGroup}
              </label>
            </legend>
            {list.map((m) => (
              <label class="inline" key={m.key}>
                <input
                  type="checkbox"
                  checked={chosen.has(m.key)}
                  onChange={(e) => {
                    toggle([m.key], e.currentTarget.checked);
                  }}
                />
                {m.name} <small class="note">({m.detail === "custom" ? nl.customMark : nl.detail[m.detail]})</small>
              </label>
            ))}
          </fieldset>
        );
      })}
      <div class="row-buttons">
        <span class="spacer" />
        <button type="button" onClick={props.onCancel}>
          {nl.cancel}
        </button>
        <button
          type="button"
          class="primary"
          disabled={chosen.size === 0}
          onClick={() => {
            if (custom === 0 || window.confirm(nl.confirmOverwriteCustom(custom))) props.onApply(level, chosen);
          }}
        >
          {nl.applyDetail(chosen.size)}
        </button>
      </div>
    </div>
  );
}

function HealthBadge({ health, timeZone }: { health: Health; timeZone: string }) {
  const text = nl.health[health.state];
  const withSince =
    health.since !== null && (health.state === "unavailable" || health.state === "stale" || health.state === "not_found")
      ? nl.healthSince(text, formatDateTime(health.since, timeZone))
      : text;
  return <span class={`badge badge-${health.state}`}>{withSince}</span>;
}

type Entities = { kind: "loading" } | { kind: "ok"; list: HaEntity[] } | { kind: "error" };

function useEntities(unit: string | null | undefined): Entities {
  const [state, setState] = useState<Entities>({ kind: "loading" });
  useEffect(() => {
    let alive = true;
    fetchEntities(unit ?? undefined)
      .then((list) => {
        if (alive) setState({ kind: "ok", list });
      })
      .catch(() => {
        if (alive) setState({ kind: "error" });
      });
    return () => {
      alive = false;
    };
  }, [unit]);
  return state;
}

function EntityLine({ e, timeZone }: { e: HaEntity; timeZone: string }) {
  return (
    <>
      <span class="grow">
        {e.name}
        <br />
        <small class="note">{e.entity_id}</small>
      </span>
      <span class="num">
        {e.state} {e.unit ?? ""}
      </span>
      <small class="note">{e.created_at !== null ? formatDate(e.created_at, timeZone) : ""}</small>
    </>
  );
}

function ReplaceSensor(props: { meetpunt: MeetpuntConfig; timeZone: string; onCancel: () => void; onPick: (id: string) => void }) {
  const { meetpunt } = props;
  const entities = useEntities(meetpunt.unit ?? undefined);
  const oldId = meetpunt.entities.find((p) => p.to === null)?.entity_id ?? null;
  const lastId = oldId ?? meetpunt.entities[meetpunt.entities.length - 1]?.entity_id ?? null;
  const ranked = useMemo(() => {
    if (entities.kind !== "ok") return [];
    const sameUnit = entities.list.filter((e) => e.unit === meetpunt.unit);
    return rankSuggestions(sameUnit, lastId, meetpunt.name);
  }, [entities, lastId, meetpunt.name, meetpunt.unit]);

  return (
    <div class="editor">
      <h3>{oldId === null ? nl.linkSensor : nl.replaceSensor}</h3>
      <p class="note">{nl.replaceIntro(meetpunt.unit ?? nl.noUnit)}</p>
      {entities.kind === "loading" && <p class="note">{nl.loading}</p>}
      {entities.kind === "error" && <p role="alert">{nl.entitiesError}</p>}
      {entities.kind === "ok" && ranked.length === 0 && <p class="note">{nl.noEntities}</p>}
      <ul class="pick-list">
        {ranked.map((e) => (
          <li key={e.entity_id}>
            <button
              type="button"
              class="pick"
              onClick={() => {
                if (window.confirm(nl.replaceConfirm(oldId, e.name))) props.onPick(e.entity_id);
              }}
            >
              <EntityLine e={e} timeZone={props.timeZone} />
            </button>
          </li>
        ))}
      </ul>
      <div class="row-buttons">
        <button type="button" onClick={props.onCancel}>
          {nl.cancel}
        </button>
      </div>
    </div>
  );
}

function AddMeetpunt(props: {
  data: MeetpuntenResponse;
  timeZone: string;
  onCancel: () => void;
  onDone: () => void;
  onError: (err: unknown) => void;
}) {
  const entities = useEntities(undefined);
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<HaEntity | null>(null);
  const [name, setName] = useState("");
  const [group, setGroup] = useState("");
  const [busy, setBusy] = useState(false);
  const groups = [...new Set(props.data.config.meetpunten.map((m) => m.group).filter((g): g is string => g !== null))];

  if (picked !== null) {
    return (
      <div class="editor">
        <h2>{nl.addMeetpunt}</h2>
        <p class="note">{nl.step2}</p>
        <p>
          {picked.name} <small class="note">{picked.entity_id}</small>
        </p>
        <label class="field">
          <span>{nl.name}</span>
          <input
            type="text"
            value={name}
            onInput={(e) => {
              setName(e.currentTarget.value);
            }}
          />
        </label>
        <label class="field">
          <span>{nl.group}</span>
          <input
            type="text"
            list="meetpunt-groups"
            value={group}
            onInput={(e) => {
              setGroup(e.currentTarget.value);
            }}
          />
          <small class="note">{nl.groupHint}</small>
        </label>
        <datalist id="meetpunt-groups">
          {groups.map((g) => (
            <option key={g} value={g} />
          ))}
        </datalist>
        <p class="note">{nl.defaultsNote}</p>
        <div class="row-buttons">
          <button
            type="button"
            onClick={() => {
              setPicked(null);
            }}
          >
            {nl.back}
          </button>
          <button type="button" onClick={props.onCancel}>
            {nl.cancel}
          </button>
          <button
            type="button"
            class="primary"
            disabled={busy || name.trim() === ""}
            onClick={() => {
              setBusy(true);
              addMeetpunt(props.data.hash, picked.entity_id, name.trim(), group.trim() === "" ? null : group.trim())
                .then(props.onDone, (err: unknown) => {
                  setBusy(false);
                  props.onError(err);
                });
            }}
          >
            {busy ? nl.saving : nl.addDone}
          </button>
        </div>
      </div>
    );
  }

  const q = query.trim().toLowerCase();
  const list =
    entities.kind === "ok"
      ? entities.list.filter(
          (e) => e.linked_to === null && (q === "" || e.name.toLowerCase().includes(q) || e.entity_id.includes(q)),
        )
      : [];
  return (
    <div class="editor">
      <h2>{nl.addMeetpunt}</h2>
      <p class="note">{nl.step1}</p>
      <input
        type="search"
        placeholder={nl.search}
        value={query}
        onInput={(e) => {
          setQuery(e.currentTarget.value);
        }}
      />
      {entities.kind === "loading" && <p class="note">{nl.loading}</p>}
      {entities.kind === "error" && <p role="alert">{nl.entitiesError}</p>}
      {entities.kind === "ok" && list.length === 0 && <p class="note">{nl.noEntities}</p>}
      {groupBy(list, (e) => e.unit).map(([unit, items]) => (
        <section key={unit ?? ""}>
          <h3>{unit ?? nl.noUnit}</h3>
          <ul class="pick-list">
            {items.map((e) => (
              <li key={e.entity_id}>
                <button
                  type="button"
                  class="pick"
                  onClick={() => {
                    setPicked(e);
                    setName(e.name);
                  }}
                >
                  <EntityLine e={e} timeZone={props.timeZone} />
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
      <div class="row-buttons">
        <button type="button" onClick={props.onCancel}>
          {nl.cancel}
        </button>
      </div>
    </div>
  );
}
