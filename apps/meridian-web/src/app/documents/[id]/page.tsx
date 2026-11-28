"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { childFor, startableItems } from "@/lib/children";
import { comparison } from "@/lib/comparison";
import { decisionsNote } from "@/lib/decisions";
import {
  addRow,
  fieldsToText,
  idsOf,
  type Row,
  recordsToRows,
  removeRow,
  rowsToRecords,
  textToFields,
  toggled,
} from "@/lib/edits";
import { evidenceLine } from "@/lib/evidence";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail, getDocument } from "@/lib/generated/client";
import { canAccept } from "@/lib/items";
import { cited, readable, recordsTable, typeName } from "@/lib/readable";
import { keepsPolling, runStatusText } from "@/lib/runStatus";
import {
  citedParentDecisions,
  decidedDecisions,
  decisionOrigins,
  firstSentence,
  sortByOrigin,
  waitingLine,
  waitingOnYou,
} from "@/lib/whatNeedsYou";
import { FlowDiagram } from "./FlowDiagram";

type Detail = components["schemas"]["DocumentDetail"];
type Block = components["schemas"]["BlockOut"];
type Decision = components["schemas"]["DecisionOut"];
type Section = components["schemas"]["SectionOut"];
type Item = components["schemas"]["ItemOut"];
type Explanation = components["schemas"]["ExplanationOut"];
type Passage = components["schemas"]["PassageOut"];
type Api = ReturnType<typeof createApi>;
type Act = (
  call: () => Promise<{ error?: unknown }>,
  after?: () => void,
) => Promise<void>;

const NO_SOURCES = "No source repositories in meridian.toml";
// The low-level TDD section whose items the page draws as diagrams (low-level-flows §3.4).
const FLOWS = "flows";
const EDIT_FIRST = "Save or cancel your edit first.";
// Wrapped text breaks long words, and text areas fill the width, so nothing overflows.
const PRE = { whiteSpace: "pre-wrap", overflowWrap: "anywhere" } as const;
const WIDE = { width: "100%", boxSizing: "border-box" } as const;

function OptionsTable({
  sec,
  choice,
}: {
  sec: Section;
  choice: NonNullable<Section["choice"]>;
}) {
  const t = comparison(
    sec.item_fields,
    sec.blocks.map((b) => ({
      label: b.label,
      fields: b.fields as Record<string, string | string[]> | null,
    })),
    choice,
  );
  return (
    <table>
      <caption>{sec.title}, side by side</caption>
      <thead>
        <tr>
          <th scope="col">Field</th>
          {t.columns.map((c) => (
            <th
              key={c.label}
              scope="col"
              style={c.rejected ? { color: "#595959" } : undefined}
            >
              {c.label}
              {c.rejected && " (rejected)"}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {t.rows.map((r) => (
          <tr key={r.field}>
            <th scope="row">{r.field}</th>
            {r.cells.map((cell, i) => (
              <td
                key={t.columns[i].label}
                style={{
                  ...PRE,
                  ...(t.columns[i].rejected ? { color: "#595959" } : {}),
                }}
              >
                {cell}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// An item block reads `label — field: value; …`; lists show comma-separated, a shape
// as `behavioural — given: …; when: …; then: …`; a cited parent passage as
// `<section>: <start of its text>`.
function blockText(b: Block, sec: Section, passages: Passage[]): string {
  if (!b.fields) return readable(b.markdown ?? "");
  const shapeFields = sec.shape_fields;
  const shown = Object.fromEntries(
    Object.entries(b.fields)
      .filter(([k]) => !(k in sec.record_fields))
      .map(([k, v]) => [
        k,
        sec.block_fields.includes(k) && v != null
          ? [v].flat().map((x) => cited(String(x), passages, 60))
          : v,
      ]),
  );
  const text = fieldsToText(shown, shapeFields);
  return `${b.label} — ${Object.entries(text)
    .map(([k, v]) =>
      shapeFields.includes(k)
        ? `${k}: ${v.replace(/^shape: (.*)\n?/, "$1 — ").replace(/\n/g, "; ")}`
        : `${k}: ${sec.list_fields.includes(k) ? v.replace(/\n/g, ", ") : v}`,
    )
    .join("; ")}`;
}

// Each `records` field of an item as a table under its line (R2).
function RecordsTables({ b, sec }: { b: Block; sec: Section }) {
  if (!b.fields) return null;
  return Object.entries(sec.record_fields).map(([k, subs]) => {
    const t = recordsTable(b.fields?.[k], subs);
    return (
      <table key={k}>
        <caption>
          {b.label} — {k}
        </caption>
        <thead>
          <tr>
            {t.columns.map((c) => (
              <th key={c} scope="col">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {t.rows.map((r, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: records have no id; the key sub-field may repeat in a draft
            <tr key={i}>
              {r.map((cell, j) => (
                <td key={t.columns[j]} style={PRE}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    );
  });
}

// The explain session's four parts under an item's text (readable-items §3.5).
function ExplanationParts({ explanation }: { explanation: Explanation }) {
  return (
    <dl>
      <dt>Background</dt>
      <dd>{explanation.background}</dd>
      <dt>In plain words</dt>
      <dd>{explanation.plain}</dd>
      <dt>The documents say</dt>
      <dd>
        {explanation.says.map((s, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: the quotes never change order
          <p key={i}>
            {s.id && <>{s.id}: </>}
            <q>{s.quote}</q>
          </p>
        ))}
        {explanation.absent && <p>{explanation.absent}</p>}
      </dd>
      <dt>If it stays</dt>
      <dd>{explanation.effect}</dd>
    </dl>
  );
}

function ItemRow({
  item,
  api,
  act,
  busy,
  answerWhy,
  childType,
}: {
  item: Item;
  api: Api;
  act: Act;
  busy: boolean;
  // The type of this document's children, which name a routed item's origin.
  childType?: string;
  // Why "Answer and suggest the edit" cannot start a run now; undefined when it can.
  answerWhy?: string;
}) {
  const [reason, setReason] = useState("");
  const [reply, setReply] = useState("");
  const path = { params: { path: { item_id: item.id } } };
  const open = item.state === "open";
  const noReason = reason.trim() === "";
  const isComment = item.kind === "comment"; // never accepted, rejected or deferred
  // `fixInChild`: the parent is right, so the finding moves to the child that raised it.
  const byReason =
    (kind: "reject" | "defer" | "overrule", fixInChild = false) =>
    () =>
      void act(
        () =>
          kind === "reject"
            ? api.POST("/items/{item_id}/reject", {
                ...path,
                body: { reason, fix_in_child: fixInChild },
              })
            : api.POST(`/items/{item_id}/${kind}`, {
                ...path,
                body: { reason },
              }),
        () => setReason(""),
      );
  return (
    <li id={`item-${item.id}`}>
      {item.kind} · {item.item_class ?? "no class"} ·{" "}
      {item.severity ?? "no rating"} · {item.state}: {item.text}
      {item.reopened && " (reopened by a review)"}
      {item.origin && (
        <p>
          From the {childType ? typeName(childType) : "child document"} of{" "}
          {item.origin}
        </p>
      )}
      {open && item.reason && <> — reason: {item.reason}</>}
      {item.explanation && <ExplanationParts explanation={item.explanation} />}
      {!open && (
        <p>
          {item.state}
          {item.reason && <> — {item.reason}</>}
        </p>
      )}
      {item.replies.slice(1).map((r, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: replies are append-only text
        <p key={i}>Reply: {r}</p>
      ))}
      {open && (
        <div>
          {canAccept(item) && (
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void act(() => api.POST("/items/{item_id}/accept", path))
              }
            >
              {item.reopened ? "Accept the point" : "Accept"}
            </button>
          )}
          {!isComment && (
            <label>
              Reason
              <input
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
          )}
          {item.reopened ? (
            <button
              type="button"
              disabled={busy || noReason}
              title={noReason ? "Write a reason first." : undefined}
              onClick={byReason("overrule")}
            >
              Overrule
            </button>
          ) : (
            <>
              {!isComment && (
                <>
                  <button
                    type="button"
                    disabled={busy || noReason}
                    title={noReason ? "Write a reason first." : undefined}
                    onClick={byReason("reject")}
                  >
                    Reject
                  </button>
                  {item.origin && (
                    <button
                      type="button"
                      disabled={busy || noReason}
                      title={
                        noReason
                          ? "Write a reason first."
                          : "The parent is right: the finding goes to the child document as a blocking item."
                      }
                      onClick={byReason("reject", true)}
                    >
                      Reject: the parent is right, fix the child
                    </button>
                  )}
                  {item.can_defer && (
                    <button
                      type="button"
                      disabled={busy || noReason}
                      title={noReason ? "Write a reason first." : undefined}
                      onClick={byReason("defer")}
                    >
                      Defer
                    </button>
                  )}
                </>
              )}
              <label>
                Reply
                <input
                  value={reply}
                  onChange={(e) => setReply(e.target.value)}
                />
              </label>
              <button
                type="button"
                disabled={busy || reply.trim() === ""}
                title={reply.trim() === "" ? "Write a reply first." : undefined}
                onClick={() =>
                  void act(
                    () =>
                      api.POST("/items/{item_id}/reply", {
                        ...path,
                        body: { body: reply },
                      }),
                    () => setReply(""),
                  )
                }
              >
                Send reply
              </button>
              <button
                type="button"
                disabled={
                  busy ||
                  (reply.trim() === "" && !isComment) ||
                  answerWhy !== undefined
                }
                title={
                  answerWhy ??
                  (reply.trim() === "" && !isComment
                    ? "Write your answer first."
                    : undefined)
                }
                onClick={() =>
                  void act(async () => {
                    // On a comment, an empty reply is fine: the comment is the instruction.
                    if (reply.trim() !== "") {
                      const sent = await api.POST("/items/{item_id}/reply", {
                        ...path,
                        body: { body: reply },
                      });
                      if (sent.error) return sent;
                      // The reply is saved: clear it now, so a failed suggest cannot send it twice.
                      setReply("");
                    }
                    return api.POST("/items/{item_id}/suggest", path);
                  })
                }
              >
                Answer and suggest the edit
              </button>
              {isComment && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void act(() => api.POST("/items/{item_id}/close", path))
                  }
                >
                  Close
                </button>
              )}
            </>
          )}
        </div>
      )}
    </li>
  );
}

const POLL_MS = 2000;
// The section of the saved revision that starts open; every other one starts folded (§3.3).
const OPEN_FIRST = "design-summary";

/**
 * One document: saved revision, the agent's suggestion, its items, and the
 * actions. Plain HTML, no editor (DEC-0011); every decision is the API's
 * (DEC-0009) -- this page renders what it returns and calls it.
 */
export default function DocumentPage() {
  const { id } = useParams<{ id: string }>();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  // At most one block is open for editing: its id, the narrative text or the field texts.
  const [editing, setEditing] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [draftFields, setDraftFields] = useState<Record<string, string>>({});
  const [draftRecords, setDraftRecords] = useState<Record<string, Row[]>>({});
  const [note, setNote] = useState("");
  const [rejectWhy, setRejectWhy] = useState<Record<string, string>>({});
  const [decisions, setDecisions] = useState<Decision[]>([]);
  // The parent's items give the origin of the parent decisions a low-level TDD cites.
  const [parentItems, setParentItems] = useState<Item[]>([]);
  // The open sections of the saved revision, by section id; absent means the default.
  const [openSections, setOpenSections] = useState<Record<string, boolean>>({});
  const openKey = `meridian-open-sections:${id}`;

  // A poll that succeeds clears the error; an action reloads with
  // `clearError` false so its own error stays until the next action or poll.
  const load = useCallback(
    async (clearError = true) => {
      try {
        const { data, error: apiError } = await getDocument(id);
        if (data) {
          const listed = await createApi().GET(
            "/documents/{document_id}/decisions",
            { params: { path: { document_id: id } } },
          );
          setDecisions(listed.data ?? []);
          setDetail(data);
          if (clearError) setError("");
        } else setError(errorDetail(apiError));
      } catch (e) {
        setError(String(e));
      }
    },
    [id],
  );

  const running = detail?.run?.state === "running";

  useEffect(() => {
    void load();
  }, [load]);

  // The parent's items, read once for each parent (not on every poll). A new parent, or
  // none, starts empty; a late answer for an earlier parent is dropped.
  const parentId = detail?.parent_id;
  useEffect(() => {
    setParentItems([]);
    if (!parentId) return;
    let live = true;
    getDocument(parentId)
      .then(({ data }) => {
        if (live && data) setParentItems(data.items);
      })
      .catch(() => {
        // Only the origins of the parent decisions lack the parent's items, until a reload.
      });
    return () => {
      live = false;
    };
  }, [parentId]);

  // The open sections of this tab (session storage: a convenience, not stored data).
  useEffect(() => {
    try {
      setOpenSections(JSON.parse(sessionStorage.getItem(openKey) ?? "{}"));
    } catch {
      // Storage blocked or unreadable: every section starts as the default.
    }
  }, [openKey]);

  function setSectionOpen(sectionId: string, isOpen: boolean) {
    if ((openSections[sectionId] ?? sectionId === OPEN_FIRST) === isOpen)
      return;
    const next = { ...openSections, [sectionId]: isOpen };
    setOpenSections(next);
    try {
      sessionStorage.setItem(openKey, JSON.stringify(next));
    } catch {
      // Storage blocked: the fold works for this page view only.
    }
  }

  // Open the block's section first, then scroll to the block (§3.3).
  function showBlock(sectionId: string, blockId: string) {
    setSectionOpen(sectionId, true);
    requestAnimationFrame(() =>
      document.getElementById(`block-${blockId}`)?.scrollIntoView(),
    );
  }

  // A link from a child's page names a block in the hash: open its section once.
  const [hashShown, setHashShown] = useState(false);
  useEffect(() => {
    if (!detail || hashShown) return;
    setHashShown(true);
    const block = /^#block-(.+)$/.exec(window.location.hash)?.[1];
    const sec = detail.sections.find((s) =>
      s.blocks.some((b) => b.block_id === block),
    );
    if (block && sec) {
      setOpenSections((prev) => ({ ...prev, [sec.id]: true }));
      requestAnimationFrame(() =>
        document.getElementById(`block-${block}`)?.scrollIntoView(),
      );
    }
  }, [detail, hashShown]);

  const polling = keepsPolling(detail?.run ?? null);

  useEffect(() => {
    if (!polling) return;
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [polling, load]);

  async function act(
    call: () => Promise<{ error?: unknown }>,
    after?: () => void,
  ) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await call();
      if (result.error) setError(errorDetail(result.error));
      else after?.();
    } catch (e) {
      setError(String(e));
    }
    await load(false);
    setBusy(false);
  }

  if (!detail)
    return <main>{error ? <p role="alert">{error}</p> : "Loading…"}</main>;

  const api = createApi();
  const status = runStatusText(detail.run);
  const editOpen = editing !== null;
  const blocked = running || busy || editOpen;
  const blockedWhy = editOpen ? EDIT_FIRST : undefined;
  const unfinished = decisionsNote(
    detail.decisions_notice,
    detail.can_record_decisions,
  );
  const seq = detail.revision?.seq;
  const startable = detail.can_start_items
    ? startableItems(
        detail.sections.find((s) => s.id === detail.child_item_section)
          ?.blocks ?? [],
        detail.children,
      )
    : new Set<string>();
  // shortcut: closed items are hidden; show them again when the owner needs the history.
  // The API sorts open items by section, then by rating, so each section is one run.
  const groups: [string, Item[]][] = [];
  for (const item of detail.items.filter((i) => i.state === "open")) {
    const section = item.section ?? "Removed text";
    const last = groups.at(-1);
    if (last?.[0] === section) last[1].push(item);
    else groups.push([section, [item]]);
  }

  function startEdit(b: Block, sec: Section) {
    const fields = b.fields ?? {};
    const records = sec.record_fields;
    setEditing(b.block_id);
    setDraftText(b.markdown ? readable(b.markdown) : "");
    setDraftFields(
      b.fields
        ? fieldsToText(
            Object.fromEntries(
              Object.entries(fields).filter(([k]) => !(k in records)),
            ),
            sec.shape_fields,
          )
        : {},
    );
    setDraftRecords(
      Object.fromEntries(
        Object.entries(records).map(([k, subs]) => [
          k,
          recordsToRows(fields[k], subs),
        ]),
      ),
    );
  }
  // The text boxes and the records tables, as the API takes them.
  function draftOut(sec: Section) {
    return {
      ...textToFields(draftFields, sec.list_fields, sec.shape_fields),
      ...Object.fromEntries(
        Object.entries(sec.record_fields).map(([k, subs]) => [
          k,
          rowsToRecords(draftRecords[k] ?? [], subs),
        ]),
      ),
    };
  }
  function saveEdit(b: Block, sec: Section) {
    let body: {
      markdown?: string;
      fields?: ReturnType<typeof draftOut>;
      base_seq: number;
    };
    try {
      body =
        b.fields === null
          ? { markdown: draftText, base_seq: seq ?? 0 }
          : {
              fields: draftOut(sec),
              base_seq: seq ?? 0,
            };
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return;
    }
    void act(
      () =>
        api.PUT("/documents/{document_id}/blocks/{block_id}", {
          params: { path: { document_id: id, block_id: b.block_id } },
          body,
        }),
      () => setEditing(null),
    );
  }
  function recordBoxes(sec: Section) {
    return Object.entries(sec.record_fields).map(([k, subs]) => {
      const rows = draftRecords[k] ?? [];
      const set = (next: Row[]) =>
        setDraftRecords({ ...draftRecords, [k]: next });
      return (
        <fieldset key={k}>
          <legend>{k}</legend>
          {rows.map((row, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: a new row has no key yet
            <p key={i}>
              {subs.map((s) => (
                <label key={s.name} style={{ marginRight: "0.5em" }}>
                  {s.name}
                  {s.many ? " (comma-separated)" : ""}{" "}
                  {/* A textarea: a text sub-field may hold line breaks, kept on save. */}
                  <textarea
                    value={row[s.name] ?? ""}
                    onChange={(e) =>
                      set(
                        rows.map((r, j) =>
                          j === i ? { ...r, [s.name]: e.target.value } : r,
                        ),
                      )
                    }
                    rows={2}
                  />
                </label>
              ))}
              <button type="button" onClick={() => set(removeRow(rows, i))}>
                Remove
              </button>
            </p>
          ))}
          <button type="button" onClick={() => set(addRow(rows, subs))}>
            Add
          </button>
        </fieldset>
      );
    });
  }
  function fieldBoxes(sec: Section) {
    return [...textBoxes(sec), ...recordBoxes(sec)];
  }
  function textBoxes(sec: Section) {
    const passages = detail?.parent_passages ?? [];
    return Object.keys(draftFields).map((k) =>
      sec.block_fields.includes(k) ? (
        <fieldset key={k}>
          <legend>{k}</legend>
          {passages.map((p) => (
            <label key={p.block_id} style={{ display: "block" }}>
              <input
                type="checkbox"
                checked={idsOf(draftFields[k]).includes(p.block_id)}
                onChange={(e) =>
                  setDraftFields({
                    ...draftFields,
                    [k]: toggled(
                      draftFields[k],
                      p.block_id,
                      e.target.checked,
                      sec.list_fields.includes(k),
                    ),
                  })
                }
              />{" "}
              {cited(p.block_id, passages)}
            </label>
          ))}
        </fieldset>
      ) : (
        <p key={k}>
          {sec.shape_fields.includes(k) ? (
            <label>
              {k}
              <br />
              <textarea
                value={draftFields[k]}
                onChange={(e) =>
                  setDraftFields({
                    ...draftFields,
                    [k]: e.target.value,
                  })
                }
                rows={4}
                style={WIDE}
              />
            </label>
          ) : (
            // A textarea: a text value may hold line breaks, and a list is one entry per line.
            <label>
              {k}
              {sec.list_fields.includes(k) ? " (one per line)" : ""}
              <br />
              <textarea
                value={draftFields[k]}
                onChange={(e) =>
                  setDraftFields({
                    ...draftFields,
                    [k]: e.target.value,
                  })
                }
                rows={sec.list_fields.includes(k) ? 3 : 2}
                style={WIDE}
              />
            </label>
          )}
        </p>
      ),
    );
  }
  function startAdd(sec: Section) {
    setEditing(`add:${sec.id}`);
    setDraftRecords(
      Object.fromEntries(Object.keys(sec.record_fields).map((k) => [k, []])),
    );
    setDraftFields(
      Object.fromEntries(
        sec.item_fields
          .filter((k) => !(k in sec.record_fields))
          .map((k) => [
            k,
            sec.shape_fields.includes(k) ? "shape: behavioural" : "",
          ]),
      ),
    );
  }
  function saveAdd(sec: Section) {
    let fields: ReturnType<typeof draftOut>;
    try {
      fields = draftOut(sec);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return;
    }
    void act(
      () =>
        api.POST("/documents/{document_id}/sections/{section_id}/items", {
          params: { path: { document_id: id, section_id: sec.id } },
          body: { fields, base_seq: seq ?? 0 },
        }),
      () => setEditing(null),
    );
  }
  const noSources = detail.sources.length === 0;
  const waiting = waitingOnYou(detail.items);
  const toCheck = sortByOrigin([
    ...decisionOrigins(decidedDecisions(detail.sections), detail.items),
    ...decisionOrigins(
      citedParentDecisions(detail.sections, detail.parent_passages),
      parentItems,
    ),
  ]);
  const canDraft = !running && !detail.revision && !detail.suggestion;

  return (
    <main>
      <p>{detail.document.type_title}</p>
      <h1>{detail.document.title}</h1>
      <p>State: {detail.state}</p>
      {detail.revision && (
        <section>
          <h2>What needs you</h2>
          <h3>Waiting on you</h3>
          {waiting.length === 0 ? (
            <p>Nothing gates ratification, and no question is open.</p>
          ) : (
            <ul>
              {waiting.map((i) => (
                <li key={i.id}>
                  <a href={`#item-${i.id}`}>
                    {i.severity ?? i.kind}: {waitingLine(i)}
                  </a>
                </li>
              ))}
            </ul>
          )}
          <h3>Decisions to check</h3>
          {toCheck.length === 0 ? (
            <p>No decided Design Decisions.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th scope="col">Decision</th>
                  <th scope="col">Question</th>
                  <th scope="col">Choice</th>
                  <th scope="col">Origin</th>
                </tr>
              </thead>
              <tbody>
                {toCheck.map((d) => (
                  <tr key={`${d.fromParent}-${d.id}`}>
                    <th scope="row">
                      {d.fromParent ? (
                        <Link
                          href={`/documents/${detail.parent_id}#block-${d.blockId}`}
                        >
                          {d.id}
                        </Link>
                      ) : (
                        <a
                          href={`#block-${d.blockId}`}
                          onClick={(e) => {
                            e.preventDefault();
                            showBlock("design-decisions", d.blockId);
                          }}
                        >
                          {d.id}
                        </a>
                      )}
                      {d.fromParent && " (from the TDD)"}
                    </th>
                    <td style={PRE}>{d.question}</td>
                    <td style={PRE}>{firstSentence(d.choice)}</td>
                    <td style={PRE}>
                      {d.originText}
                      {d.answer && <>: {d.answer}</>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}

      {detail.parent_id && (
        <p>
          <Link href={`/documents/${detail.parent_id}`}>
            Parent {detail.parent_type?.toUpperCase()}
          </Link>
        </p>
      )}
      {detail.parent_notice && <p role="status">{detail.parent_notice}</p>}
      {unfinished && <p role="status">{unfinished.text}</p>}
      {detail.evidence_summary && (
        <p>{evidenceLine(detail.evidence_summary)}</p>
      )}
      {detail.children.map((c) => (
        <p key={c.id}>
          <Link href={`/documents/${c.id}`}>
            Open the {detail.child_type?.toUpperCase()}: {c.title}
          </Link>
        </p>
      ))}
      {detail.can_extract && (
        <button
          type="button"
          disabled={blocked}
          title={blockedWhy}
          onClick={() =>
            void act(() =>
              api.POST("/documents/{document_id}/extract", {
                params: { path: { document_id: id } },
              }),
            )
          }
        >
          Extract features
        </button>
      )}
      {detail.can_options && (
        <button
          type="button"
          disabled={blocked}
          title={blockedWhy}
          onClick={() =>
            void act(() =>
              api.POST("/documents/{document_id}/options", {
                params: { path: { document_id: id } },
              }),
            )
          }
        >
          Propose options
        </button>
      )}
      {detail.can_design && (
        <button
          type="button"
          disabled={blocked}
          title={blockedWhy}
          onClick={() =>
            void act(() =>
              api.POST("/documents/{document_id}/design", {
                params: { path: { document_id: id } },
              }),
            )
          }
        >
          Next design round
        </button>
      )}
      {detail.can_low_level_design && (
        <button
          type="button"
          disabled={blocked}
          title={blockedWhy}
          onClick={() =>
            void act(() =>
              api.POST("/documents/{document_id}/low-level-design", {
                params: { path: { document_id: id } },
              }),
            )
          }
        >
          Draft the design
        </button>
      )}
      {detail.can_design_details && (
        <button
          type="button"
          disabled={blocked}
          title={blockedWhy}
          onClick={() =>
            void act(() =>
              api.POST("/documents/{document_id}/design-details", {
                params: { path: { document_id: id } },
              }),
            )
          }
        >
          Draft the details
        </button>
      )}
      {detail.can_record_decisions && (
        <button
          type="button"
          disabled={blocked}
          title={blockedWhy}
          onClick={() =>
            void act(() =>
              api.POST("/documents/{document_id}/decisions", {
                params: { path: { document_id: id } },
              }),
            )
          }
        >
          {unfinished?.retryLabel ?? "Record the decisions"}
        </button>
      )}
      {detail.can_start_child && (
        <button
          type="button"
          disabled={blocked}
          title={blockedWhy}
          onClick={() =>
            void act(() =>
              api.POST("/documents/{document_id}/child", {
                params: { path: { document_id: id } },
              }),
            )
          }
        >
          Start the {detail.child_type?.toUpperCase()}
        </button>
      )}
      {detail.describable && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const chosen = new FormData(e.currentTarget).getAll("source");
            void act(() =>
              api.POST("/documents/{document_id}/describe", {
                params: { path: { document_id: id } },
                body: { sources: chosen.map(String) },
              }),
            );
          }}
        >
          <fieldset disabled={blocked || !detail.can_describe}>
            <legend>Describe the current architecture</legend>
            {detail.sources.map((name) => (
              <label key={name}>
                <input type="checkbox" name="source" value={name} /> {name}{" "}
              </label>
            ))}
          </fieldset>
          <button
            type="submit"
            disabled={blocked || !detail.can_describe}
            title={noSources ? NO_SOURCES : blockedWhy}
          >
            Describe
          </button>
          {noSources && <span> {NO_SOURCES}</span>}
        </form>
      )}
      {status && <p data-testid="run-status">{status}</p>}
      {running && <p>Actions are off while the agent is working.</p>}
      {error && (
        <p role="alert" style={PRE}>
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      {editOpen && <p>{EDIT_FIRST}</p>}

      {detail.revision && (
        <section>
          <h2>Saved revision {detail.revision.seq}</h2>
          {detail.sections.map((sec) => (
            <details
              key={sec.id}
              open={openSections[sec.id] ?? sec.id === OPEN_FIRST}
              onToggle={(e) => setSectionOpen(sec.id, e.currentTarget.open)}
            >
              <summary>
                <h3 style={{ display: "inline" }}>
                  {sec.title} ({sec.blocks.length})
                </h3>
              </summary>
              {sec.blocks.map((b) => (
                <div key={b.block_id} id={`block-${b.block_id}`}>
                  {editing === b.block_id ? (
                    <div>
                      {b.fields === null ? (
                        <label>
                          Text
                          <br />
                          <textarea
                            value={draftText}
                            onChange={(e) => setDraftText(e.target.value)}
                            rows={6}
                            style={WIDE}
                          />
                        </label>
                      ) : (
                        fieldBoxes(sec)
                      )}
                      <button
                        type="button"
                        disabled={running || busy}
                        onClick={() => saveEdit(b, sec)}
                      >
                        Save
                      </button>
                      <button type="button" onClick={() => setEditing(null)}>
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <>
                      <pre style={PRE}>
                        {blockText(b, sec, detail.parent_passages)}
                      </pre>
                      {sec.id === FLOWS && b.fields && (
                        <FlowDiagram
                          blockId={b.block_id}
                          label={b.label}
                          fields={b.fields}
                        />
                      )}
                      <RecordsTables b={b} sec={sec} />
                      <button
                        type="button"
                        disabled={running || busy || editOpen}
                        title={blockedWhy}
                        onClick={() => startEdit(b, sec)}
                      >
                        Edit
                      </button>
                      {sec.id === detail.child_item_section &&
                        (startable.has(b.label) ? (
                          <button
                            type="button"
                            disabled={blocked}
                            title={blockedWhy}
                            onClick={() =>
                              void act(() =>
                                api.POST("/documents/{document_id}/child", {
                                  params: { path: { document_id: id } },
                                  body: { item: b.label },
                                }),
                              )
                            }
                          >
                            Start the low-level TDD
                          </button>
                        ) : (
                          childFor(b.label, detail.children) && (
                            <Link
                              href={`/documents/${childFor(b.label, detail.children)?.id}`}
                            >
                              Open the {detail.child_type?.toUpperCase()}
                            </Link>
                          )
                        ))}
                      {sec.has_details && (
                        <button
                          type="button"
                          disabled={blocked}
                          title={blockedWhy}
                          onClick={() =>
                            void act(() =>
                              api.POST(
                                "/documents/{document_id}/features/{feature_id}/details",
                                {
                                  params: {
                                    path: {
                                      document_id: id,
                                      feature_id: b.label,
                                    },
                                  },
                                },
                              ),
                            )
                          }
                        >
                          Draft details
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={blocked}
                        title={blockedWhy}
                        onClick={() => {
                          setEditing(`comment:${b.block_id}`);
                          setDraftText("");
                        }}
                      >
                        Comment
                      </button>
                    </>
                  )}
                  {editing === `comment:${b.block_id}` && (
                    <div>
                      <label>
                        Comment
                        <br />
                        <textarea
                          value={draftText}
                          onChange={(e) => setDraftText(e.target.value)}
                          rows={3}
                          style={WIDE}
                        />
                      </label>
                      <button
                        type="button"
                        disabled={running || busy || draftText.trim() === ""}
                        title={
                          draftText.trim() === ""
                            ? "Write a comment first."
                            : undefined
                        }
                        onClick={() =>
                          void act(
                            () =>
                              api.POST(
                                "/documents/{document_id}/blocks/{block_id}/comments",
                                {
                                  params: {
                                    path: {
                                      document_id: id,
                                      block_id: b.block_id,
                                    },
                                  },
                                  body: { body: draftText },
                                },
                              ),
                            () => setEditing(null),
                          )
                        }
                      >
                        Send comment
                      </button>
                      <button type="button" onClick={() => setEditing(null)}>
                        Cancel
                      </button>
                    </div>
                  )}
                </div>
              ))}
              {sec.choice && sec.blocks.length > 0 && (
                <OptionsTable sec={sec} choice={sec.choice} />
              )}
              {sec.part === "structured" &&
                !sec.system_filled &&
                (editing === `add:${sec.id}` ? (
                  <div>
                    {fieldBoxes(sec)}
                    <button
                      type="button"
                      disabled={running || busy}
                      onClick={() => saveAdd(sec)}
                    >
                      Save
                    </button>
                    <button type="button" onClick={() => setEditing(null)}>
                      Cancel
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    disabled={blocked}
                    title={blockedWhy}
                    onClick={() => startAdd(sec)}
                  >
                    Add
                  </button>
                ))}
            </details>
          ))}
          {detail.unclaimed.length > 0 && (
            <p>Not taken by a low-level TDD: {detail.unclaimed.join(", ")}</p>
          )}
          {[...new Set(detail.coverage.map((c) => c.section))].map(
            (section) => (
              <section key={section}>
                <h3>Coverage of {section}</h3>
                <ul>
                  {detail.coverage
                    .filter((c) => c.section === section)
                    .map((c) => (
                      <li key={c.target_id}>
                        {c.target_id} — {c.target_text}:{" "}
                        {c.claimed_by.length > 0
                          ? c.claimed_by.join(", ")
                          : "nothing names it (gap)"}
                      </li>
                    ))}
                </ul>
              </section>
            ),
          )}
          <p>
            <label>
              Note for the agent
              <br />
              <textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                rows={3}
                style={WIDE}
              />
            </label>
          </p>
          <button
            type="button"
            disabled={blocked || note.trim() === ""}
            title={
              blockedWhy ??
              (note.trim() === "" ? "Write a note first." : undefined)
            }
            onClick={() =>
              void act(
                () =>
                  api.POST("/documents/{document_id}/revise", {
                    params: { path: { document_id: id } },
                    body: { note },
                  }),
                () => setNote(""),
              )
            }
          >
            Revise
          </button>
          {(
            [
              ["Review", false],
              ["Full review", true],
            ] as const
          ).map(([label, full]) => (
            <button
              key={label}
              type="button"
              disabled={blocked}
              title={blockedWhy}
              onClick={() =>
                void act(() =>
                  api.POST("/documents/{document_id}/review", {
                    params: { path: { document_id: id } },
                    body: { full },
                  }),
                )
              }
            >
              {label}
            </button>
          ))}
        </section>
      )}

      {detail.suggestions.length > 0 && (
        <section>
          <h2>Suggestions</h2>
          {detail.suggestions.map((sg) => {
            const why = rejectWhy[sg.id] ?? "";
            return (
              <div key={sg.id}>
                <p>{sg.reason}</p>
                {sg.out_of_date && <p>This suggestion is out of date.</p>}
                <pre style={PRE}>{readable(sg.changes_markdown)}</pre>
                <button
                  type="button"
                  disabled={blocked || sg.out_of_date}
                  title={
                    blockedWhy ??
                    (sg.out_of_date
                      ? "This suggestion is out of date."
                      : undefined)
                  }
                  onClick={() =>
                    void act(() =>
                      api.POST("/suggestions/{suggestion_id}/accept", {
                        params: { path: { suggestion_id: sg.id } },
                      }),
                    )
                  }
                >
                  Accept
                </button>
                <label>
                  Reason for rejecting
                  <input
                    value={why}
                    onChange={(e) =>
                      setRejectWhy({ ...rejectWhy, [sg.id]: e.target.value })
                    }
                  />
                </label>
                <button
                  type="button"
                  disabled={running || busy || why.trim() === ""}
                  title={
                    why.trim() === "" ? "Write a reason first." : undefined
                  }
                  onClick={() =>
                    void act(
                      () =>
                        api.POST("/suggestions/{suggestion_id}/reject", {
                          params: { path: { suggestion_id: sg.id } },
                          body: { reason: why },
                        }),
                      () => setRejectWhy({ ...rejectWhy, [sg.id]: "" }),
                    )
                  }
                >
                  Reject
                </button>
              </div>
            );
          })}
        </section>
      )}

      {detail.suggestion && (
        <section>
          <h2>Suggestion</h2>
          <pre style={PRE}>{readable(detail.suggestion.markdown)}</pre>
          <button
            type="button"
            disabled={running || busy}
            onClick={() =>
              detail.suggestion &&
              void act(() =>
                api.POST("/documents/{document_id}/suggestion/accept", {
                  params: { path: { document_id: id } },
                  body: { suggestion_id: detail.suggestion?.id ?? "" },
                }),
              )
            }
          >
            Accept
          </button>
          <p>
            <label>
              Reason for rejecting
              <br />
              <textarea
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                rows={3}
                style={WIDE}
              />
            </label>
          </p>
          <button
            type="button"
            disabled={running || busy || reason.trim() === ""}
            onClick={() =>
              void act(
                () =>
                  api.POST("/documents/{document_id}/suggestion/reject", {
                    params: { path: { document_id: id } },
                    body: { reason },
                  }),
                () => setReason(""),
              )
            }
          >
            Reject
          </button>
        </section>
      )}

      {groups.length > 0 && (
        <section>
          <h2>Items</h2>
          {groups.map(([section, items]) => (
            <div key={section}>
              <h3>{section}</h3>
              <ul>
                {items.map((item) => (
                  <ItemRow
                    key={item.id}
                    item={item}
                    api={api}
                    act={act}
                    busy={running || busy}
                    childType={detail.child_type ?? undefined}
                    answerWhy={
                      editOpen
                        ? EDIT_FIRST
                        : running
                          ? "Wait for the agent's run to finish."
                          : undefined
                    }
                  />
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}

      {decisions.length > 0 && (
        <section>
          <h2>Decisions for Binnacle</h2>
          <ul>
            {decisions.map((d) => {
              const why = rejectWhy[d.decision_id] ?? "";
              const path = { params: { path: { decision_id: d.decision_id } } };
              return (
                <li key={d.decision_id}>
                  {d.item}: {d.outcome} ({d.status})
                  {d.status === "waiting" && (
                    <div>
                      <button
                        type="button"
                        disabled={blocked}
                        title={blockedWhy}
                        onClick={() =>
                          void act(() =>
                            api.POST("/decisions/{decision_id}/promote", path),
                          )
                        }
                      >
                        Promote
                      </button>
                      <label>
                        Reason for declining
                        <input
                          value={why}
                          onChange={(e) =>
                            setRejectWhy({
                              ...rejectWhy,
                              [d.decision_id]: e.target.value,
                            })
                          }
                        />
                      </label>
                      <button
                        type="button"
                        disabled={blocked || why.trim() === ""}
                        title={
                          why.trim() === ""
                            ? "Write a reason first."
                            : undefined
                        }
                        onClick={() =>
                          void act(
                            () =>
                              api.POST("/decisions/{decision_id}/decline", {
                                ...path,
                                body: { reason: why },
                              }),
                            () =>
                              setRejectWhy({
                                ...rejectWhy,
                                [d.decision_id]: "",
                              }),
                          )
                        }
                      >
                        Decline
                      </button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {detail.revision && (
        <section>
          <h2>Ratify</h2>
          {!detail.gate.can_ratify && (
            <ul>
              {detail.gate.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          )}
          {detail.gate.not_checked.length > 0 && (
            <>
              <p>Not checked:</p>
              <ul>
                {detail.gate.not_checked.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </>
          )}
          <button
            type="button"
            disabled={blocked || !detail.gate.can_ratify}
            title={
              blockedWhy ??
              (detail.gate.can_ratify ? undefined : "See the reasons above.")
            }
            onClick={() =>
              void act(
                () =>
                  api.POST("/documents/{document_id}/ratify", {
                    params: { path: { document_id: id } },
                    body: { revision_seq: seq ?? 0 },
                  }),
                () => setNotice(`Ratified revision ${seq}.`),
              )
            }
          >
            Ratify
          </button>
        </section>
      )}

      {canDraft && (
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void act(() =>
              api.POST("/documents/{document_id}/draft", {
                params: { path: { document_id: id } },
              }),
            )
          }
        >
          {detail.run?.state === "failed" ? "Retry" : "Draft again"}
        </button>
      )}
    </main>
  );
}
