"use client";

import { useCallback, useEffect, useState } from "react";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  inEffectNote,
  type Limit,
  limitText,
  parseLimit,
  READ_ONLY_NOTE,
  SAVED,
  type SettingsOut,
  toRequest,
} from "@/lib/settings";

type Layer = SettingsOut["types"][string];
type Limits = NonNullable<Layer["limits"]>;
type Switches = SettingsOut["agents"];
type Profile = SettingsOut["profiles"][number];
type Source = SettingsOut["sources"][number];

const LIMIT_KEYS: [keyof Limits, string][] = [
  ["time_cap_seconds", "Time cap (seconds)"],
  ["max_attempts", "Max attempts"],
  ["prompt_chars", "Prompt characters"],
  ["tool_calls", "Tool calls"],
  ["read_chars", "Read characters"],
  ["input_tokens", "Input tokens"],
  ["output_tokens", "Output tokens"],
];

const PASSES: [keyof Switches, string][] = [
  ["consistency_pass", "Consistency pass"],
  ["rating_pass", "Rating pass"],
  ["explain_pass", "Explain pass"],
  ["completeness_pass", "Completeness pass"],
  ["owner_brief_pass", "Owner brief pass"],
  ["web_lookups", "Web lookups"],
  ["delete_transcripts", "Delete transcripts"],
];

const EFFORTS = ["low", "medium", "high", "xhigh", "max"];

/** One limit field: it keeps the typed text, so a wrong entry stays on screen (marked). */
function LimitInput(props: {
  label: string;
  value: Limit | undefined;
  onChange: (v: Limit) => void;
  onValid: (ok: boolean) => void;
}) {
  const [text, setText] = useState(limitText(props.value));
  const bad = parseLimit(text) === "invalid";
  return (
    <label>
      {props.label}
      <input
        value={text}
        placeholder="not set"
        aria-invalid={bad}
        onChange={(e) => {
          const t = e.target.value;
          const v = parseLimit(t);
          setText(t);
          props.onValid(v !== "invalid");
          if (v !== "invalid") props.onChange(v);
        }}
      />
    </label>
  );
}

function ProfileSelect(props: {
  label: string;
  value: string | null | undefined;
  names: string[];
  onChange: (v: string | null) => void;
}) {
  return (
    <label>
      {props.label}
      <select
        value={props.value ?? ""}
        onChange={(e) => props.onChange(e.target.value || null)}
      >
        <option value="">not set</option>
        {props.names.map((n) => (
          <option key={n}>{n}</option>
        ))}
      </select>
    </label>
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

  const limitFields = (
    group: "types" | "verbs" | "shared",
    name: string,
    limits: Limits,
  ) => (
    <fieldset key={`${gen}-${group}-${name}`} className="choices">
      <legend>Limits</legend>
      {LIMIT_KEYS.map(([key, label]) => (
        <LimitInput
          key={key}
          label={label}
          value={limits[key]}
          onChange={(v) => setLimit(group, name, key, v)}
          onValid={valid(`${group}.${name}.${key}`)}
        />
      ))}
    </fieldset>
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
  const verbRow = (v: string) => {
    const e = s.in_effect[v];
    return (
      <div key={v}>
        <h3>{v}</h3>
        <ProfileSelect
          label="Profile"
          value={s.verbs[v].profile}
          names={names}
          onChange={(p) => setLayer("verbs", v, { profile: p })}
        />
        {s.verbs[v].limits && limitFields("verbs", v, s.verbs[v].limits)}
        {e && <p>{inEffectNote(e.profile)}</p>}
        {e &&
          Object.entries(e.limits).map(([k, note]) => (
            <p key={k}>
              {k}: {inEffectNote(note)}
            </p>
          ))}
      </div>
    );
  };

  return (
    <main>
      <h1>Settings</h1>

      <section>
        <h2>Agents</h2>
        <p>
          {PASSES.map(([key, label]) => (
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
          ))}
        </p>
        <label>
          Research skip
          <select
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
        </label>
      </section>

      <section>
        <h2>Shared limits</h2>
        {limitFields("shared", "", s.shared_limits)}
      </section>

      <section>
        <h2>Profiles</h2>
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Backend</th>
              <th>Model</th>
              <th>Effort</th>
              <th>API key file</th>
              <th />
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
                  <input
                    aria-label="Backend"
                    value={p.backend}
                    onChange={(e) => setProfile(i, { backend: e.target.value })}
                  />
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
                    value={p.api_key_file ?? ""}
                    onChange={(e) =>
                      setProfile(i, { api_key_file: e.target.value || null })
                    }
                  />
                </td>
                <td>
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
              profiles: [...s.profiles, { name: "", backend: "", model: "" }],
            })
          }
        >
          Add profile
        </button>
      </section>

      <section>
        <h2>Types</h2>
        {Object.keys(s.types).map((t) => (
          <div key={t}>
            <h3>{t}</h3>
            <ProfileSelect
              label="Profile"
              value={s.types[t].profile}
              names={names}
              onChange={(p) => setLayer("types", t, { profile: p })}
            />
            {limitFields("types", t, s.types[t].limits ?? {})}
          </div>
        ))}
      </section>

      <section>
        <h2>Verbs</h2>
        <ProfileSelect
          label="Default profile"
          value={s.verbs.default?.profile}
          names={names}
          onChange={(p) => setLayer("verbs", "default", { profile: p })}
        />
        {runVerbs.map(verbRow)}
        {sessionVerbs.map(verbRow)}
      </section>

      <section>
        <h2>Sources</h2>
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Path</th>
              <th>Ref</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {s.sources.map((src, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: rows have no id; every field is controlled by the state
              <tr key={`${gen}-${i}`}>
                <td>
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
                <td>
                  <input
                    aria-label="Source ref"
                    value={src.ref}
                    onChange={(e) => setSource(i, { ref: e.target.value })}
                  />
                </td>
                <td>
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

      <section>
        <h2>Folders</h2>
        <label>
          Scratch folder
          <input
            value={s.scratch_dir}
            onChange={(e) => set({ scratch_dir: e.target.value })}
          />
        </label>
      </section>

      <section>
        <h2>Read-only</h2>
        <dl>
          <dt>Operator</dt>
          <dd>{s.operator}</dd>
          <dt>Portal origin</dt>
          <dd>{s.portal_origin}</dd>
        </dl>
        <p>{READ_ONLY_NOTE}</p>
      </section>

      {error && <p role="alert">{error}</p>}
      {conflict && (
        <button type="button" onClick={load}>
          Reload
        </button>
      )}
      {saved && <p role="status">{SAVED}</p>}
      <button type="button" onClick={save} disabled={busy || bad.size > 0}>
        Save
      </button>
    </main>
  );
}
