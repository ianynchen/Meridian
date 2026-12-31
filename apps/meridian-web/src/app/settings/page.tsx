"use client";

import { useCallback, useEffect, useState } from "react";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  AGENT_TYPE_ORDER,
  effectMinutes,
  type InEffect,
  inEffectNote,
  LIMIT_LABELS,
  type Limit,
  type Limits,
  limitText,
  minutesText,
  modelOptions,
  parseLimit,
  parseMinutes,
  profileOptions,
  READ_ONLY_NOTE,
  SAVED,
  type SettingsOut,
  sourceLabel,
  typeInfo,
  verbInfo,
  verbOrder,
} from "@/lib/settings";
import { DevelopmentFields } from "./DevelopmentFields";
import { ImprovementFields } from "./ImprovementFields";
import { saveSettings } from "./saveSettings";

type Layer = SettingsOut["types"][string];
type Switches = SettingsOut["agents"];
type Profile = SettingsOut["profiles"][number];
type Source = SettingsOut["sources"][number];

const LIMIT_KEYS = Object.entries(LIMIT_LABELS) as [keyof Limits, string][];

const PASSES: [keyof Switches, string][] = [
  ["consistency_pass", "Consistency"],
  ["rating_pass", "Rating"],
  ["explain_pass", "Explain"],
  ["completeness_pass", "Completeness"],
  ["examples_pass", "Examples"],
  ["owner_brief_pass", "Owner brief"],
  ["appraisal", "Appraisal"],
];

const BACKENDS = ["claude", "codex", "langchain"];

const EFFORTS = ["low", "medium", "high", "xhigh", "max"];

/** One limit cell: it keeps the typed text, so a wrong entry stays on screen (marked).
 * An empty cell shows the value in effect in grey, and under it the layer that set it.
 * The time cap is in minutes; the file keeps seconds. */
function LimitInput(props: {
  label: string;
  value: Limit | undefined;
  minutes: boolean;
  effect?: InEffect;
  onChange: (v: Limit) => void;
  onValid: (ok: boolean) => void;
}) {
  const show = props.minutes ? minutesText : limitText;
  const parse = props.minutes ? parseMinutes : parseLimit;
  const [text, setText] = useState(show(props.value));
  const bad = parse(text) === "invalid";
  const effect = props.effect && {
    value: props.minutes
      ? effectMinutes(props.effect.value)
      : props.effect.value,
    from: sourceLabel(props.effect.source),
  };
  return (
    <>
      <input
        className="num"
        inputMode={props.minutes ? "decimal" : "numeric"}
        aria-label={props.label}
        title={
          effect && props.effect
            ? inEffectNote({ value: effect.value, source: props.effect.source })
            : undefined
        }
        value={text}
        placeholder={effect ? effect.value : "—"}
        aria-invalid={bad}
        onChange={(e) => {
          const t = e.target.value;
          const v = parse(t);
          setText(t);
          props.onValid(v !== "invalid");
          if (v !== "invalid") props.onChange(v);
        }}
      />
      {effect?.from && text.trim() === "" && (
        <span className="from">{effect.from}</span>
      )}
    </>
  );
}

function ProfileSelect(props: {
  id?: string;
  label: string;
  value: string | null | undefined;
  names: string[];
  effect?: InEffect;
  onChange: (v: string | null) => void;
}) {
  const from = props.effect && sourceLabel(props.effect.source);
  return (
    <select
      id={props.id}
      aria-label={props.label}
      value={props.value ?? ""}
      onChange={(e) => props.onChange(e.target.value || null)}
    >
      <option value="">
        {props.effect
          ? `${props.effect.value}${from ? ` (${from})` : ""}`
          : "not set"}
      </option>
      {profileOptions(props.names, props.value).map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}

/** The name of a row: the name, its key as in meridian.toml, and what it does. */
function RowName(props: { name: string; id?: string; help: string }) {
  return (
    <>
      <span className="nm">{props.name}</span>
      {props.id && (
        <>
          {" "}
          <span className="id">{props.id}</span>
        </>
      )}
      {props.help && <span className="help">{props.help}</span>}
    </>
  );
}

/** The settings page: it edits meridian.toml through `PUT /settings` (the run
 * coordinator swaps the new settings in at once). */
export default function SettingsPage() {
  const [s, setS] = useState<SettingsOut | null>(null);
  const [gen, setGen] = useState(0); // a new value remounts the limit fields
  const [bad, setBad] = useState<Set<string>>(new Set());
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const { data, error: apiError } = await createApi().GET("/settings");
      if (data) {
        setS(data);
        setBad(new Set());
        setGen((g) => g + 1);
        setError("");
        setConflict(false);
        setSaved(false);
      } else setError(errorDetail(apiError));
    } catch (e) {
      setError(String(e));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // "Change settings" links to a section: it is there only after the first read.
  const loaded = s !== null;
  useEffect(() => {
    if (loaded && location.hash)
      document.getElementById(location.hash.slice(1))?.scrollIntoView();
  }, [loaded]);

  if (!s)
    return (
      <main>
        <h1>Settings</h1>
        {error ? <p role="alert">{error}</p> : <p>Loading…</p>}
      </main>
    );

  const set = (patch: Partial<SettingsOut>) => {
    setS({ ...s, ...patch });
    setSaved(false);
  };
  const valid = (id: string) => (ok: boolean) =>
    setBad((b) => {
      const n = new Set(b);
      if (ok) n.delete(id);
      else n.add(id);
      return n;
    });
  const names = s.profiles.map((p) => p.name);
  const setProfile = (i: number, patch: Partial<Profile>) =>
    set({
      profiles: s.profiles.map((p, j) => (j === i ? { ...p, ...patch } : p)),
    });
  const setSource = (i: number, patch: Partial<Source>) =>
    set({
      sources: s.sources.map((p, j) => (j === i ? { ...p, ...patch } : p)),
    });
  const setLayer = (
    group: "types" | "verbs",
    name: string,
    patch: Partial<Layer>,
  ) =>
    set({ [group]: { ...s[group], [name]: { ...s[group][name], ...patch } } });
  const setLimit = (
    group: "types" | "verbs" | "shared",
    name: string,
    key: keyof Limits,
    v: Limit,
  ) => {
    if (group === "shared")
      set({ shared_limits: { ...s.shared_limits, [key]: v } });
    else
      setLayer(group, name, {
        limits: { ...s[group][name].limits, [key]: v },
      });
  };

  const limitCells = (
    group: "types" | "verbs" | "shared",
    name: string,
    limits: Limits,
    rowLabel: string,
  ) =>
    LIMIT_KEYS.map(([key, label]) => (
      <td key={key} className="num">
        <LimitInput
          key={`${gen}-${group}-${name}-${key}`}
          label={`${label}, ${rowLabel}`}
          value={limits[key]}
          minutes={key === "time_cap_seconds"}
          effect={
            group === "verbs" ? s.in_effect[name]?.limits[key] : undefined
          }
          onChange={(v) => setLimit(group, name, key, v)}
          onValid={valid(`${group}.${name}.${key}`)}
        />
      </td>
    ));

  async function save() {
    if (!s) return;
    setBusy(true);
    setError("");
    setConflict(false);
    setSaved(false);
    try {
      const { data, error: apiError, response } = await saveSettings(s);
      if (data) {
        setS(data);
        setGen((g) => g + 1);
        setSaved(true);
      } else {
        setError(errorDetail(apiError));
        setConflict(response.status === 409);
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  // The types in the page's order, then any type the API names that the page does not know.
  const types = [
    ...AGENT_TYPE_ORDER.filter((t) => t in s.types),
    ...Object.keys(s.types).filter((t) => !AGENT_TYPE_ORDER.includes(t)),
  ];
  const verbsOf = (t: string) =>
    verbOrder(Object.keys(s.verb_types).filter((v) => s.verb_types[v] === t));
  const verbRow = (v: string) => {
    const info = verbInfo(v);
    const own = s.verbs[v];
    return (
      <tr key={v} className="verb">
        <th scope="row">
          <RowName name={info.name} id={v} help={info.help} />
        </th>
        <td>
          <ProfileSelect
            label={`Profile, ${info.name}`}
            value={own?.profile}
            names={names}
            effect={s.in_effect[v]?.profile}
            onChange={(p) => setLayer("verbs", v, { profile: p })}
          />
        </td>
        {own?.limits
          ? limitCells("verbs", v, own.limits, info.name)
          : LIMIT_KEYS.map(([key]) => {
              // a session verb has no table: it takes the limits of its type
              const e = s.in_effect[v]?.limits[key];
              const from = e && sourceLabel(e.source);
              return (
                <td
                  key={key}
                  className="num fixed"
                  title="This verb runs inside another run; it takes the limits of its agent type."
                >
                  {e
                    ? key === "time_cap_seconds"
                      ? effectMinutes(e.value)
                      : e.value
                    : "—"}
                  {from && <span className="from">{from}</span>}
                </td>
              );
            })}
      </tr>
    );
  };
  const checkbox = (key: keyof Switches, label: string) => (
    <label key={key}>
      <input
        type="checkbox"
        checked={s.agents[key] as boolean}
        onChange={(e) =>
          set({ agents: { ...s.agents, [key]: e.target.checked } })
        }
      />
      {label}
    </label>
  );

  return (
    <main className="settings">
      <div className="head">
        <h1>Settings</h1>
      </div>
      <p className="lead">
        The settings of <code>meridian.toml</code>. A save writes the file, and
        new runs use the new settings at once.
      </p>

      <section aria-labelledby="agents">
        <h2 id="agents">Agents</h2>
        <div className="rows">
          <div>
            <span className="row-label" id="passes">
              Passes
            </span>
            <fieldset className="checks" aria-labelledby="passes">
              {PASSES.map(([key, label]) => checkbox(key, label))}
            </fieldset>
          </div>
          <div>
            <label htmlFor="research-skip" className="row-label">
              Research skip
            </label>
            <select
              id="research-skip"
              value={s.agents.research_skip}
              onChange={(e) =>
                set({
                  agents: {
                    ...s.agents,
                    research_skip: e.target.value as Switches["research_skip"],
                  },
                })
              }
            >
              <option value="ask">ask</option>
              <option value="rule">rule</option>
              <option value="assisted">assisted</option>
            </select>
          </div>
          <div>
            <span className="row-label" id="other">
              Other
            </span>
            <fieldset className="checks" aria-labelledby="other">
              {checkbox("web_lookups", "Web lookups")}
              {checkbox("delete_transcripts", "Delete transcripts")}
            </fieldset>
          </div>
        </div>
      </section>

      <DevelopmentFields
        values={s.development}
        onChange={(development) => set({ development })}
      />

      <section aria-labelledby="profiles">
        <h2 id="profiles">Profiles</h2>
        <table className="edit">
          <thead>
            <tr>
              <th scope="col" className="c-name">
                Name
              </th>
              <th scope="col" className="c-backend">
                Backend
              </th>
              <th scope="col">Model</th>
              <th scope="col" className="c-effort">
                Effort
              </th>
              <th scope="col">API key file</th>
              <th scope="col">
                <span className="sr-only">Remove</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {s.profiles.map((p, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: rows have no id; every field is controlled by the state
              <tr key={`${gen}-${i}`}>
                <td>
                  <input
                    aria-label="Profile name"
                    value={p.name}
                    onChange={(e) => setProfile(i, { name: e.target.value })}
                  />
                </td>
                <td>
                  <select
                    aria-label="Backend"
                    value={p.backend}
                    onChange={(e) => setProfile(i, { backend: e.target.value })}
                  >
                    {!BACKENDS.includes(p.backend) && (
                      <option value={p.backend}>{p.backend || "choose"}</option>
                    )}
                    {BACKENDS.map((b) => (
                      <option key={b}>{b}</option>
                    ))}
                  </select>
                </td>
                <td>
                  <input
                    aria-label="Model"
                    list={`models-${i}`}
                    value={p.model}
                    onChange={(e) => setProfile(i, { model: e.target.value })}
                  />
                  <datalist id={`models-${i}`}>
                    {modelOptions(
                      p.backend,
                      s.profiles
                        // not this row's own model: it is the text being typed
                        .filter((q, j) => j !== i && q.backend === p.backend)
                        .map((q) => q.model)
                        .filter(Boolean),
                    ).map((m) => (
                      <option key={m} value={m} />
                    ))}
                  </datalist>
                </td>
                <td>
                  <select
                    aria-label="Effort"
                    value={p.effort ?? ""}
                    onChange={(e) =>
                      setProfile(i, { effort: e.target.value || null })
                    }
                  >
                    <option value="">not set</option>
                    {EFFORTS.map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </td>
                <td>
                  <input
                    aria-label="API key file (a path)"
                    placeholder={
                      p.backend === "langchain" ? "required" : "not used"
                    }
                    value={p.api_key_file ?? ""}
                    onChange={(e) =>
                      setProfile(i, { api_key_file: e.target.value || null })
                    }
                  />
                </td>
                <td className="act">
                  <button
                    type="button"
                    onClick={() =>
                      set({ profiles: s.profiles.filter((_, j) => j !== i) })
                    }
                  >
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <button
          type="button"
          onClick={() =>
            set({
              profiles: [
                ...s.profiles,
                { name: "", backend: "claude", model: "" },
              ],
            })
          }
        >
          Add profile
        </button>
      </section>

      <section aria-labelledby="limits">
        <h2 id="limits">Agents by layer</h2>
        <p className="hint">
          A value is used in this order: the verb, then its agent type, then all
          agents, then the shipped value. An empty box is not set; its grey
          number is the value in effect. Type <code>none</code> for no limit.
        </p>
        <div className="rows">
          <div>
            <label htmlFor="default-profile" className="row-label">
              Default profile
            </label>
            <ProfileSelect
              id="default-profile"
              label="Default profile"
              value={s.verbs.default?.profile}
              names={names}
              onChange={(p) => setLayer("verbs", "default", { profile: p })}
            />
          </div>
        </div>
        <div className="scroll">
          <table className="edit limits" aria-labelledby="limits">
            <thead>
              <tr>
                <th scope="col">Agent type and verb</th>
                <th scope="col">Profile</th>
                {LIMIT_KEYS.map(([key, label]) => (
                  <th key={key} scope="col" className="num">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr className="type">
                <th scope="row">
                  <RowName
                    name="All agents"
                    id="[agents]"
                    help="Each agent, when its type and verb set no value."
                  />
                </th>
                <td className="none">—</td>
                {limitCells("shared", "", s.shared_limits, "all agents")}
              </tr>
            </tbody>
            {types.map((t) => {
              const info = typeInfo(t);
              return (
                <tbody key={t}>
                  <tr className="type">
                    <th scope="row">
                      <RowName name={info.name} id={t} help={info.help} />
                    </th>
                    <td>
                      <ProfileSelect
                        label={`Profile, ${info.name}`}
                        value={s.types[t].profile}
                        names={names}
                        onChange={(p) => setLayer("types", t, { profile: p })}
                      />
                    </td>
                    {limitCells("types", t, s.types[t].limits ?? {}, info.name)}
                  </tr>
                  {verbsOf(t).map(verbRow)}
                </tbody>
              );
            })}
          </table>
        </div>
      </section>

      <ImprovementFields
        key={`improvement-${gen}`}
        values={s.agents}
        onChange={(patch) => set({ agents: { ...s.agents, ...patch } })}
        valid={valid}
      />

      <section aria-labelledby="sources">
        <h2 id="sources">Sources</h2>
        <table className="edit">
          <thead>
            <tr>
              <th scope="col">Name</th>
              <th scope="col">Path</th>
              <th scope="col">Branch</th>
              <th scope="col">
                <span className="sr-only">Remove</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {s.sources.map((src, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: rows have no id; every field is controlled by the state
              <tr key={`${gen}-${i}`}>
                <td className="name">
                  <input
                    aria-label="Source name"
                    value={src.name}
                    onChange={(e) => setSource(i, { name: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    aria-label="Source path"
                    value={src.path}
                    onChange={(e) => setSource(i, { path: e.target.value })}
                  />
                </td>
                <td className="name">
                  <input
                    aria-label="Source branch"
                    value={src.ref}
                    onChange={(e) => setSource(i, { ref: e.target.value })}
                  />
                </td>
                <td className="act">
                  <button
                    type="button"
                    onClick={() =>
                      set({ sources: s.sources.filter((_, j) => j !== i) })
                    }
                  >
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <button
          type="button"
          onClick={() =>
            set({
              sources: [...s.sources, { name: "", path: "", ref: "main" }],
            })
          }
        >
          Add source
        </button>
      </section>

      <section aria-labelledby="folders">
        <h2 id="folders">Folders</h2>
        <div className="rows">
          <div>
            <label htmlFor="scratch" className="row-label">
              Scratch folder
            </label>
            <input
              id="scratch"
              className="wide"
              value={s.scratch_dir}
              onChange={(e) => set({ scratch_dir: e.target.value })}
            />
          </div>
        </div>
      </section>

      <section aria-labelledby="read-only">
        <h2 id="read-only">Read-only</h2>
        <dl className="rows">
          <div>
            <dt className="row-label">Operator</dt>
            <dd className="id">{s.operator}</dd>
          </div>
          <div>
            <dt className="row-label">Portal origin</dt>
            <dd className="id">{s.portal_origin}</dd>
          </div>
        </dl>
        <p className="hint">{READ_ONLY_NOTE}</p>
      </section>

      <div className="savebar">
        <div>
          {error && <p role="alert">{error}</p>}
          {saved && <p role="status">{SAVED}</p>}
          {!error && !saved && bad.size > 0 && (
            <p className="hint">
              A box is marked: its value is not permitted. A limit is a whole
              number or <code>none</code>.
            </p>
          )}
        </div>
        {conflict && (
          <button type="button" onClick={load}>
            Reload
          </button>
        )}
        <button
          type="button"
          className="primary"
          onClick={save}
          disabled={busy || bad.size > 0}
        >
          {busy ? "Saving…" : "Save"}
        </button>
      </div>
    </main>
  );
}
