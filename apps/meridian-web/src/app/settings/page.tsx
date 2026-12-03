"use client";

import { useCallback, useEffect, useState } from "react";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  type InEffect,
  inEffectNote,
  LIMIT_LABELS,
  type Limit,
  type Limits,
  limitText,
  parseLimit,
  profileOptions,
  READ_ONLY_NOTE,
  SAVED,
  type SettingsOut,
  toRequest,
} from "@/lib/settings";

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
  ["owner_brief_pass", "Owner brief"],
];

const BACKENDS = ["claude", "codex", "langchain"];

const EFFORTS = ["low", "medium", "high", "xhigh", "max"];

/** One limit cell: it keeps the typed text, so a wrong entry stays on screen (marked).
 * An empty cell shows the value in effect, and under it where that value comes from. */
function LimitInput(props: {
  label: string;
  value: Limit | undefined;
  effect?: InEffect;
  onChange: (v: Limit) => void;
  onValid: (ok: boolean) => void;
}) {
  const [text, setText] = useState(limitText(props.value));
  const bad = parseLimit(text) === "invalid";
  // "shipped" is the plain case; a source shows only when a layer of the file set the value
  const showSource =
    props.effect && props.effect.source !== "shipped" && text.trim() === "";
  return (
    <>
      <input
        className="num"
        inputMode="numeric"
        aria-label={props.label}
        title={props.effect ? inEffectNote(props.effect) : undefined}
        value={text}
        placeholder={props.effect ? props.effect.value : "—"}
        aria-invalid={bad}
        onChange={(e) => {
          const t = e.target.value;
          const v = parseLimit(t);
          setText(t);
          props.onValid(v !== "invalid");
          if (v !== "invalid") props.onChange(v);
        }}
      />
      {showSource && <span className="from">{props.effect?.source}</span>}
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
  return (
    <select
      id={props.id}
      aria-label={props.label}
      title={props.effect ? inEffectNote(props.effect) : undefined}
      value={props.value ?? ""}
      onChange={(e) => props.onChange(e.target.value || null)}
    >
      <option value="">
        {props.effect
          ? `${props.effect.value} (${props.effect.source})`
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
          effect={
            group === "verbs" ? s.in_effect[name]?.limits[key] : undefined
          }
          onChange={(v) => setLimit(group, name, key, v)}
          onValid={valid(`${group}.${name}.${key}`)}
        />
      </td>
    ));

  const limitHead = (first: string) => (
    <thead>
      <tr>
        <th scope="col">{first}</th>
        <th scope="col">Profile</th>
        {LIMIT_KEYS.map(([key, label]) => (
          <th key={key} scope="col" className="num">
            {label}
          </th>
        ))}
      </tr>
    </thead>
  );

  async function save() {
    if (!s) return;
    setBusy(true);
    setError("");
    setConflict(false);
    setSaved(false);
    try {
      const {
        data,
        error: apiError,
        response,
      } = await createApi().PUT("/settings", { body: toRequest(s) });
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

  const runVerbs = Object.keys(s.verbs).filter(
    (v) => v !== "default" && s.verbs[v].limits,
  );
  const sessionVerbs = Object.keys(s.verbs).filter(
    (v) => v !== "default" && !s.verbs[v].limits,
  );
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
                    value={p.model}
                    onChange={(e) => setProfile(i, { model: e.target.value })}
                  />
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
        <h2 id="limits">Layers</h2>
        <p className="hint">
          An empty box is not set: the next layer applies (verb, then agent
          type, then all agents, then the shipped value). A grey number is the
          value in effect. Type <code>none</code> for no limit.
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

        <h3 id="agent-types">Agent types</h3>
        <table className="edit limits" aria-labelledby="agent-types">
          {limitHead("Agent type")}
          <tbody>
            <tr>
              <th scope="row">All agents</th>
              <td className="none">—</td>
              {limitCells("shared", "", s.shared_limits, "all agents")}
            </tr>
            {Object.keys(s.types).map((t) => (
              <tr key={t}>
                <th scope="row">{t}</th>
                <td>
                  <ProfileSelect
                    label={`Profile, ${t}`}
                    value={s.types[t].profile}
                    names={names}
                    onChange={(p) => setLayer("types", t, { profile: p })}
                  />
                </td>
                {limitCells("types", t, s.types[t].limits ?? {}, t)}
              </tr>
            ))}
          </tbody>
        </table>

        <h3 id="verbs">Verbs</h3>
        <table className="edit limits" aria-labelledby="verbs">
          {limitHead("Verb")}
          <tbody>
            {runVerbs.map((v) => (
              <tr key={v}>
                <th scope="row">{v}</th>
                <td>
                  <ProfileSelect
                    label={`Profile, ${v}`}
                    value={s.verbs[v].profile}
                    names={names}
                    effect={s.in_effect[v]?.profile}
                    onChange={(p) => setLayer("verbs", v, { profile: p })}
                  />
                </td>
                {limitCells("verbs", v, s.verbs[v].limits ?? {}, v)}
              </tr>
            ))}
            {sessionVerbs.map((v) => (
              <tr key={v}>
                <th scope="row">{v}</th>
                <td>
                  <ProfileSelect
                    label={`Profile, ${v}`}
                    value={s.verbs[v].profile}
                    names={names}
                    effect={s.in_effect[v]?.profile}
                    onChange={(p) => setLayer("verbs", v, { profile: p })}
                  />
                </td>
                {LIMIT_KEYS.map(([key]) => {
                  const e = s.in_effect[v]?.limits[key];
                  return (
                    <td
                      key={key}
                      className="num fixed"
                      title="A session verb takes the limits of its agent type."
                    >
                      {e?.value ?? "—"}
                      {e && e.source !== "shipped" && (
                        <span className="from">{e.source}</span>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </section>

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
              A limit box holds a value that is not a whole number or{" "}
              <code>none</code>.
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
