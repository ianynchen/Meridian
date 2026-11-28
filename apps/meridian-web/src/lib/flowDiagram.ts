/** A flow record of a low-level TDD (low-level-flows §3.1), as the page receives it. */
type Fields = Record<string, unknown>;

const CALLER = "Caller";

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function list(value: unknown): string[] {
  const values = Array.isArray(value) ? value : [value];
  return values.filter((v): v is string => typeof v === "string" && v !== "");
}

function rows(value: unknown): Fields[] {
  return Array.isArray(value)
    ? value.filter((r): r is Fields => typeof r === "object" && r !== null)
    : [];
}

const CODES: Record<string, string> = {
  "#": "#35;",
  ";": "#59;",
  "<": "#lt;",
  ">": "#gt;",
  "%": "#37;",
};

/** Model text as Mermaid label text: `#`, `;`, `<`, `>` and `%` (a `%%` directive) as entity codes (in one pass, so
 * a code is not escaped again), and a line break as a space, so a label can end no
 * statement. */
export function escapeLabel(value: string): string {
  return value
    .replace(/[#;<>%]/g, (c) => CODES[c])
    .replace(/[\r\n]+/g, " ")
    .trim();
}

/** The Mermaid sequenceDiagram of one flow (low-level-flows §3.4): a participant for the
 * caller, each actor and each called contract; the call of `implements` from the caller;
 * one arrow per step with its key; each non-success ending as a `break` block after its
 * `after` step; and a note with the writes and releases of each success ending. An ending
 * whose `after` names no step comes last (the check `flow-step-after` names it). */
export function flowDiagram(fields: Fields): string {
  const steps = rows(fields.steps);
  const endings = rows(fields.endings);
  // key -> [id, label]; a name's key starts with ":", so no actor named Caller is the caller
  const ids = new Map<string, [string, string]>();
  const register = (key: string, label: string): string => {
    let entry = ids.get(key);
    if (entry === undefined) {
      entry = [`p${ids.size}`, label];
      ids.set(key, entry);
    }
    return entry[0];
  };
  const participant = (name: string): string => register(`:${name}`, name);
  const caller = register("caller", CALLER);
  const body: string[] = [];
  const first = participant(text(steps[0]?.actor) || "Flow");
  const operation = text(fields.implements) || text(fields.name);
  body.push(
    `${caller}->>${first}: ${escapeLabel(`${operation}(${list(fields.inputs).join(", ")})`)}`,
  );
  const ending = (e: Fields, actor: string) => {
    const returns = `${actor}-->>${caller}: ${escapeLabel(text(e.returns)) || "returns"}`;
    if (text(e.kind) === "success") {
      const releases = list(e.releases);
      const note = `${text(e.name)}: writes ${text(e.writes)}${
        releases.length ? `, releases ${releases.join(", ")}` : ""
      }`;
      body.push(`Note over ${actor}: ${escapeLabel(note)}`, returns);
    } else {
      const why = list(e.handles).join(", ") || text(e.kind);
      body.push(
        `break ${escapeLabel(`${text(e.name)} (${why})`)}`,
        `  ${returns}`,
        "end",
      );
    }
  };
  // the breaks first, so the success ending's return closes the diagram
  const ordered = [
    ...endings.filter((e) => text(e.kind) !== "success"),
    ...endings.filter((e) => text(e.kind) === "success"),
  ];
  const keys = new Set(steps.map((s) => text(s.step)));
  for (const step of steps) {
    const key = text(step.step);
    const actor = participant(text(step.actor) || "Flow");
    const called = text(step.calls);
    const target = called ? participant(called.split(".")[0]) : actor;
    const action = called
      ? `${called} ${text(step.action)}`
      : text(step.action);
    body.push(`${actor}->>${target}: ${escapeLabel(`${key} ${action}`)}`);
    for (const e of ordered) {
      if (text(e.after) === key) ending(e, actor);
    }
  }
  for (const e of ordered) {
    if (!keys.has(text(e.after))) ending(e, first);
  }
  const head = [...ids.values()].map(
    ([id, label]) => `participant ${id} as ${escapeLabel(label)}`,
  );
  return ["sequenceDiagram", ...head, ...body].join("\n");
}
