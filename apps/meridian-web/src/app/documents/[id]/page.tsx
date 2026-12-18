"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { Fragment, useCallback, useEffect, useState } from "react";
import { blockName, idTargets, shownParts } from "@/lib/blockText";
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
import {
  dependsOnNothing,
  originText,
  waitGroups,
} from "@/lib/integrationPlan";
import { openItemGroups } from "@/lib/itemGroups";
import { ownerBriefNotes } from "@/lib/ownerBrief";
import {
  cited,
  exportFileName,
  fieldLabel,
  readable,
  recordsTable,
  typeName,
} from "@/lib/readable";
import {
  claimGroups,
  evidenceHref,
  RESEARCH,
  STATUS_WORDS,
  webHref,
} from "@/lib/research";
import { keepsPolling, runStatusText } from "@/lib/runStatus";
import { PART, REVIEW_WORDS } from "@/lib/systemReview";
import {
  citedParentDecisions,
  clarificationDecisions,
  coverageGroups,
  decidedDecisions,
  decisionOrigins,
  firstSentence,
  firstToAnswer,
  sortByOrigin,
  waitingLine,
  waitingOnYou,
} from "@/lib/whatNeedsYou";
import { ProjectCrumb, useProject } from "../ProjectCrumb";
import { FlowDiagram } from "./FlowDiagram";
import {
  type Act,
  type Api,
  ExplanationParts,
  ItemText,
  ReplyAccept,
  WaitingFold,
} from "./ItemParts";
import { OwnerBrief } from "./OwnerBrief";
import { PlanNeeds, WorkOrderNeeds } from "./PlanNeeds";
import { ResearchDialog } from "./ResearchDialog";

type Detail = components["schemas"]["DocumentDetail"];
type Block = components["schemas"]["BlockOut"];
type Decision = components["schemas"]["DecisionOut"];
type Section = components["schemas"]["SectionOut"];
type Item = components["schemas"]["ItemOut"];
type Passage = components["schemas"]["PassageOut"];
type Waits = components["schemas"]["WaitsOut"];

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
            <th scope="row">{fieldLabel(r.field)}</th>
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

/** A block as its reader sees it: an item's id, then one line for each field with its
 * name; a narrative block as its text. */
function BlockBody({
  b,
  sec,
  passages,
  links,
  last,
  shownAs,
  hide,
}: {
  b: Block;
  sec: Section;
  passages: Passage[];
  // A field shown in its own way: its label and its value (an integration work order's waits).
  shownAs?: Record<string, [string, React.ReactNode]>;
  // Fields that the page shows in another place (a claim's subject is its group's heading).
  hide?: string[];
  // Each item id as a link to its block; ids that name no block stay text.
  links?: (id: string) => React.ReactNode;
  // A last row, its label and its value: what a work order needs from other components, or
  // an integration work order's empty "Depends on".
  last?: [string, React.ReactNode];
}) {
  const parts = shownParts(b, sec, passages)?.filter(
    ([field]) => !hide?.includes(field),
  );
  if (!parts) return <div className="prose">{readable(b.markdown ?? "")}</div>;
  const name = blockName(b);
  return (
    <>
      {(name || b.label.trim()) && (
        <h4 className="block-label">
          {name && <span className="block-name">{name} </span>}
          {b.label.trim() && <span className="id">{b.label}</span>}
        </h4>
      )}
      <dl className="fields">
        {parts.map(([field, text]) => (
          <div key={field}>
            <dt>{shownAs?.[field]?.[0] ?? fieldLabel(field)}</dt>
            <dd>
              {shownAs?.[field]
                ? shownAs[field][1]
                : links && sec.list_fields.includes(field)
                  ? text.split(", ").map((id, n) => (
                      // biome-ignore lint/suspicious/noArrayIndexKey: a list of ids in its stored order
                      <span key={n}>
                        {n > 0 && ", "}
                        {links(id)}
                      </span>
                    ))
                  : text}
            </dd>
          </div>
        ))}
        {last && (
          <div>
            <dt>{last[0]}</dt>
            <dd>{last[1]}</dd>
          </div>
        )}
      </dl>
    </>
  );
}

/** A research claim's status as a label, and its source as a link (research.md §7). */
function claimShown(
  fields: Block["fields"],
): Record<string, [string, React.ReactNode]> {
  const status = String(fields?.status ?? "");
  const url = String(fields?.url ?? "");
  const href = webHref(url);
  return {
    status: [
      "Status",
      <span key="status" className="tag none">
        {STATUS_WORDS[status] ?? status}
      </span>,
    ],
    url: [
      "Source",
      href ? (
        <a key="url" href={href} target="_blank" rel="noreferrer">
          {url}
        </a>
      ) : (
        url
      ),
    ],
    evidence: [
      "Source",
      [fields?.evidence ?? []].flat().map((cite) => {
        const at = evidenceHref(String(cite));
        return (
          <div key={String(cite)}>
            {at ? (
              <a href={at} target="_blank" rel="noreferrer">
                {String(cite)}
              </a>
            ) : (
              String(cite)
            )}
          </div>
        );
      }),
    ],
  };
}

/** An integration work order's waits: each component's name, then its work orders, each a
 * link to its block on the component's plan. */
function WaitsFor({ waits }: { waits: Waits[] }) {
  return (
    <>
      <ul className="wait-list">
        {waitGroups(waits).map((g) => (
          <li key={g.name}>
            <span>{g.name}</span>
            <span>
              {g.parts.map((p, n) =>
                p.href ? (
                  <Link
                    // biome-ignore lint/suspicious/noArrayIndexKey: the parts of one line in order
                    key={n}
                    className="wo-link"
                    aria-label={p.label}
                    href={p.href}
                  >
                    {p.text}
                  </Link>
                ) : (
                  p.text
                ),
              )}
            </span>
          </li>
        ))}
      </ul>
      <span className="wait-note">
        and what these need, as the work queue shows
      </span>
    </>
  );
}

// Each `records` field of an item as a table under its line (R2).
function RecordsTables({ b, sec }: { b: Block; sec: Section }) {
  if (!b.fields) return null;
  return Object.entries(sec.record_fields).map(([k, subs]) => {
    const t = recordsTable(b.fields?.[k], subs);
    return (
      <table key={k}>
        <caption>
          {b.label} — {fieldLabel(k)}
        </caption>
        <thead>
          <tr>
            {t.columns.map((c) => (
              <th key={c} scope="col">
                {fieldLabel(c)}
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

function ItemRow({
  item,
  api,
  act,
  busy,
  answerWhy,
  childType,
  reviewHref,
  landed,
}: {
  item: Item;
  // a link opened this item (`#item-<id>`): it shows the landing mark
  landed?: boolean;
  api: Api;
  act: Act;
  busy: boolean;
  // Where a finding of the review of all plans links: the review on the Plans page.
  reviewHref?: string;
  // The type of this document's children, which name a routed item's origin.
  childType?: string;
  // Why "Suggest edit from this answer" cannot start a run now; undefined when it can.
  answerWhy?: string;
}) {
  const [reason, setReason] = useState("");
  const path = { params: { path: { item_id: item.id } } };
  const open = item.state === "open";
  const noReason = reason.trim() === "";
  const isComment = item.kind === "comment"; // never accepted, rejected or deferred
  const fromReview = item.raised_by === "system-review";
  const origin = originText(
    item.origin,
    childType,
    fromReview ? item.created_at : undefined,
    { open, gates: item.gates },
  );
  // the words that link to the review on the Plans page
  const [before, after] = origin.split(REVIEW_WORDS);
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
    <li id={`item-${item.id}`} className={landed ? "landed" : undefined}>
      {item.kind} · {item.item_class ?? "no class"} ·{" "}
      {item.severity ?? "no rating"} · {item.state}
      {item.reopened && " (reopened by a review)"}
      <ItemText item={item} />
      {(item.origin || fromReview) && (
        <p>
          {fromReview && reviewHref && after !== undefined ? (
            <>
              {before}
              <Link href={reviewHref}>{REVIEW_WORDS}</Link>
              {after}
            </>
          ) : (
            origin
          )}
        </p>
      )}
      {open && item.reason && <> — reason: {item.reason}</>}
      {item.explanation && (
        <details>
          <summary>Explanation</summary>
          <ExplanationParts explanation={item.explanation} />
        </details>
      )}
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
          <ReplyAccept
            item={item}
            api={api}
            act={act}
            busy={busy}
            answerWhy={answerWhy}
          />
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
                  {item.origin && !fromReview && (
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
// The sections that are open when the page opens: the summary of a design, and the content
// of a plan (owner, 2026-12-01: the work orders must be in view).
const OPEN_FIRST = [
  "design-summary",
  "plan-summary",
  "work-orders",
  "integration-summary",
  "system-scenarios",
  "integration-work-orders",
];

/**
 * One document: saved revision, the agent's suggestion, its items, and the
 * actions. Plain HTML, no editor (DEC-0011); every decision is the API's
 * (DEC-0009) -- this page renders what it returns and calls it.
 */
export default function DocumentPage() {
  const { id } = useParams<{ id: string }>();
  const project = useProject(id);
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
  // The research check whose dialog the owner closed or confirmed: its run id.
  const [checkDone, setCheckDone] = useState<string | null>(null);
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

  // The block or section that a link opened last: it shows a tint that fades (MERIDIAN-110).
  const [landed, setLanded] = useState<string | null>(null);

  function setSectionOpen(sectionId: string, isOpen: boolean) {
    if ((openSections[sectionId] ?? OPEN_FIRST.includes(sectionId)) === isOpen)
      return;
    const next = { ...openSections, [sectionId]: isOpen };
    setOpenSections(next);
    try {
      sessionStorage.setItem(openKey, JSON.stringify(next));
    } catch {
      // Storage blocked: the fold works for this page view only.
    }
  }

  // Open the block's section first, then scroll to the block (§3.3); no block: the section.
  function showBlock(sectionId: string, blockId: string | null) {
    setSectionOpen(sectionId, true);
    const anchor = blockId ? `block-${blockId}` : `section-${sectionId}`;
    setLanded(null);
    requestAnimationFrame(() => {
      setLanded(anchor);
      document.getElementById(anchor)?.scrollIntoView();
    });
  }

  // A link from a child's page names a block (or a section, owner-brief §3.5) in the hash:
  // open its section once. A link from the Plans page names an item (a design gap): show it
  // in the Items list, also when it is closed.
  const [hashShown, setHashShown] = useState(false);
  const [shownItem, setShownItem] = useState<string | null>(null);
  useEffect(() => {
    if (!detail || hashShown) return;
    setHashShown(true);
    const item = /^#item-(.+)$/.exec(window.location.hash)?.[1];
    if (item && detail.items.some((i) => i.id === item)) {
      setShownItem(item);
      setLanded(`item-${item}`);
      requestAnimationFrame(() =>
        document.getElementById(`item-${item}`)?.scrollIntoView(),
      );
      return;
    }
    // A block by its id, or by its label: another plan's page names a work order so.
    const named = /^#block-(.+)$/.exec(window.location.hash)?.[1];
    const section = /^#section-(.+)$/.exec(window.location.hash)?.[1];
    const isNamed = (b: Block) => b.block_id === named || b.label === named;
    const sec = detail.sections.find(
      (s) => s.id === section || s.blocks.some(isNamed),
    );
    const block = sec?.blocks.find(isNamed)?.block_id;
    if (sec) {
      setOpenSections((prev) => ({ ...prev, [sec.id]: true }));
      const anchor = block ? `block-${block}` : `section-${sec.id}`;
      setLanded(anchor);
      requestAnimationFrame(() =>
        document.getElementById(anchor)?.scrollIntoView(),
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
  const check = detail.research_check;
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
  const groups = openItemGroups(detail.items, shownItem);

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
          <legend>{fieldLabel(k)}</legend>
          {rows.map((row, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: a new row has no key yet
            <p key={i}>
              {subs.map((s) => (
                <label
                  key={s.name}
                  style={{ display: "inline-block", marginRight: "0.5em" }}
                >
                  {fieldLabel(s.name)}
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
          <legend>{fieldLabel(k)}</legend>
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
              {fieldLabel(k)}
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
              {fieldLabel(k)}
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
  // The decisions of a plan are its clarifications. Its work orders name many decisions of
  // the design in `follows`; the owner checked those at the design, so a plan does not list
  // them again (owner, 2026-12-01: the work orders were below 40 such rows).
  const isPlan = detail.sections.some((s) => s.id === "work-orders");
  const toCheck = sortByOrigin([
    ...decisionOrigins(decidedDecisions(detail.sections), detail.items),
    ...clarificationDecisions(detail.sections),
    ...(isPlan
      ? []
      : decisionOrigins(
          citedParentDecisions(detail.sections, detail.parent_passages),
          parentItems,
        )),
  ]);
  const targets = idTargets(
    detail.sections,
    detail.parent_passages,
    detail.item_places,
  );
  // An item id as a link to its block (its text `text`): in this document, in the parent's,
  // or in a document further above.
  const idLink = (itemId: string, text = itemId) => {
    const to = targets.get(itemId);
    if (!to) return text;
    if (to.section === null)
      return (
        <Link
          href={`/documents/${to.documentId ?? detail.parent_id}#block-${to.blockId}`}
        >
          {text}
        </Link>
      );
    const section = to.section;
    return (
      <a
        href={`#block-${to.blockId}`}
        onClick={(e) => {
          e.preventDefault();
          showBlock(section, to.blockId);
        }}
      >
        {text}
      </a>
    );
  };
  const integration = detail.integration;
  // On an integration plan, a key flow or a component of the TDD shows its name, then its id
  // (DESIGN: meaning before ids); a criterion that a component's own tests prove says which.
  const linkOf = (itemId: string) => {
    const name = integration?.names[itemId];
    if (name)
      return (
        <>
          {idLink(itemId, name)} <span className="id">{itemId}</span>
        </>
      );
    const by = integration?.proven_elsewhere[itemId];
    if (!by) return idLink(itemId);
    return (
      <>
        {idLink(itemId)}{" "}
        <span className="proven-by">· proven elsewhere by {by}</span>
      </>
    );
  };
  // The API decides: no run, no suggestion, no content but research, and the research gate
  // passes (research.md §16).
  const canDraft = !running && detail.can_draft;
  // Why "Suggest edit from this answer" cannot start a run now (Items list and "Waiting on you").
  const answerWhy = editOpen
    ? EDIT_FIRST
    : running
      ? "Wait for the agent's run to finish."
      : undefined;
  const briefNotes = ownerBriefNotes(
    detail.owner_brief?.revision_seq ?? null,
    detail.revision?.seq ?? null,
    detail.run?.owner_brief_pending ?? false,
  );

  return (
    <main>
      <ProjectCrumb
        project={project}
        type={typeName(detail.document.doc_type)}
      />
      <h1>{detail.document.title}</h1>
      <p>State: {detail.state}</p>
      {detail.revision && (
        <p>
          Go to:{" "}
          {detail.needs && (
            <>
              <a href="#needs">Needs</a> ·{" "}
            </>
          )}
          {detail.sections
            .filter((s) => OPEN_FIRST.includes(s.id))
            .map((s) => (
              <span key={s.id}>
                <a
                  href={`#section-${s.id}`}
                  onClick={(e) => {
                    // a section that the owner folded opens again
                    e.preventDefault();
                    showBlock(s.id, null);
                  }}
                >
                  {s.title} ({s.blocks.length})
                </a>
                {" · "}
              </span>
            ))}
          {groups.length > 0 && (
            <>
              <a href="#items">Items</a> ·{" "}
            </>
          )}
          <a href="#ratify">Ratify</a>
        </p>
      )}
      {detail.revision && (
        <p>
          <button
            type="button"
            onClick={() => {
              // made at the click: the document is not copied into the page on each render
              const url = URL.createObjectURL(
                new Blob([readable(detail.revision?.markdown ?? "")], {
                  type: "text/markdown;charset=utf-8",
                }),
              );
              const link = document.createElement("a");
              link.href = url;
              link.download = exportFileName(
                detail.document.title,
                detail.document.doc_type,
              );
              link.click();
              setTimeout(() => URL.revokeObjectURL(url), 60_000);
            }}
          >
            Export as Markdown
          </button>
        </p>
      )}
      {detail.needs && <PlanNeeds needs={detail.needs} />}
      {detail.revision && (briefNotes.length > 0 || detail.owner_brief) && (
        <OwnerBrief
          brief={detail.owner_brief ?? null}
          notes={briefNotes}
          documentId={id}
          sections={detail.sections}
          onShow={showBlock}
        />
      )}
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
                  <WaitingFold
                    item={i}
                    line={waitingLine(i)}
                    api={api}
                    act={act}
                    busy={running || busy}
                    answerWhy={answerWhy}
                    openAtStart={i.id === firstToAnswer(waiting)}
                  />
                </li>
              ))}
            </ul>
          )}
          {toCheck.length === 0 ? (
            <>
              <h3>Decisions to check</h3>
              <p>
                {isPlan
                  ? "No clarification yet: the plan has no decision of its own."
                  : "No decided Design Decisions."}
              </p>
            </>
          ) : (
            // On a plan a long table is folded, so the work orders stay near the top. On a
            // design the table is what the owner checks before Ratify: it stays open.
            <details open={!isPlan || toCheck.length <= 10}>
              <summary>
                <h3 style={{ display: "inline" }}>
                  Decisions to check ({toCheck.length})
                </h3>
              </summary>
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
                              showBlock(
                                d.sectionId ?? "design-decisions",
                                d.blockId,
                              );
                            }}
                          >
                            {d.id}
                          </a>
                        )}
                        {d.fromParent &&
                          ` (from the ${typeName(detail.parent_type ?? "tdd")})`}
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
            </details>
          )}
        </section>
      )}

      {detail.parent_id && (
        <p>
          <Link href={`/documents/${detail.parent_id}`}>
            Parent {typeName(detail.parent_type ?? "")}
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
            Open the {typeName(detail.child_type ?? "")}: {c.title}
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
      {detail.can_plan && (
        <button
          type="button"
          disabled={blocked}
          title={blockedWhy}
          onClick={() =>
            void act(() =>
              api.POST("/documents/{document_id}/plan", {
                params: { path: { document_id: id } },
              }),
            )
          }
        >
          Write the plan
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
          Start the {typeName(detail.child_type ?? "")}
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
      {check &&
        check.verdicts.length > 0 &&
        !running &&
        checkDone !== check.run_id && (
          <ResearchDialog
            check={check}
            // the configured sources, and the check's (a new PRD's from its creation)
            sources={[...new Set([...detail.sources, ...check.sources])].sort()}
            busy={blocked}
            onConfirm={(body) =>
              void act(
                () =>
                  api.POST("/documents/{document_id}/research/choice", {
                    params: { path: { document_id: id } },
                    body,
                  }),
                () => setCheckDone(check.run_id),
              )
            }
            onClose={() => setCheckDone(check.run_id)}
          />
        )}
      {detail.can_research && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const chosen = new FormData(e.currentTarget).getAll("source");
            void act(() =>
              api.POST("/documents/{document_id}/research", {
                params: { path: { document_id: id } },
                body: { sources: chosen.map(String) },
              }),
            );
          }}
        >
          {detail.sources.length > 0 && (
            <fieldset disabled={blocked}>
              <legend>Research: the sources to read</legend>
              {detail.sources.map((name) => (
                <label key={name}>
                  <input type="checkbox" name="source" value={name} /> {
                    name
                  }{" "}
                </label>
              ))}
            </fieldset>
          )}
          <button type="submit" disabled={blocked} title={blockedWhy}>
            Run the research
          </button>
        </form>
      )}
      {detail.can_skip_research && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const reason = String(
              new FormData(e.currentTarget).get("reason") ?? "",
            );
            void act(() =>
              api.POST("/documents/{document_id}/research/skip", {
                params: { path: { document_id: id } },
                body: { reason },
              }),
            );
          }}
        >
          <label>
            Why skip the research?{" "}
            <input name="reason" required disabled={blocked} />
          </label>{" "}
          <button type="submit" disabled={blocked} title={blockedWhy}>
            Skip the research
          </button>
        </form>
      )}
      {detail.research_wait && <p>{detail.research_wait}</p>}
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
              id={`section-${sec.id}`}
              className={landed === `section-${sec.id}` ? "landed" : undefined}
              open={openSections[sec.id] ?? OPEN_FIRST.includes(sec.id)}
              onToggle={(e) => setSectionOpen(sec.id, e.currentTarget.open)}
            >
              <summary>
                <h3 style={{ display: "inline" }}>
                  {sec.title} ({sec.blocks.length})
                </h3>
              </summary>
              {(sec.id === RESEARCH
                ? claimGroups(sec.blocks).flatMap((g) =>
                    g.blocks.map((b, n) => ({
                      b,
                      subject: n === 0 && g.subject,
                    })),
                  )
                : sec.blocks.map((b) => ({ b, subject: "" }))
              ).map(({ b, subject }) => (
                <Fragment key={b.block_id}>
                  {subject && (
                    <h4 className="subject">{fieldLabel(subject)}</h4>
                  )}
                  <div
                    id={`block-${b.block_id}`}
                    className={
                      landed === `block-${b.block_id}`
                        ? "block landed"
                        : "block"
                    }
                  >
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
                        <BlockBody
                          b={b}
                          sec={sec}
                          passages={detail.parent_passages}
                          links={linkOf}
                          hide={sec.id === RESEARCH ? ["subject"] : undefined}
                          shownAs={
                            sec.id === RESEARCH
                              ? claimShown(b.fields)
                              : sec.id === "integration-work-orders" &&
                                  integration?.waits[b.label]?.length
                                ? {
                                    waits: [
                                      "Waits for",
                                      <WaitsFor
                                        key="waits"
                                        waits={integration.waits[b.label]}
                                      />,
                                    ],
                                  }
                                : undefined
                          }
                          last={
                            sec.id === "work-orders" && detail.needs
                              ? [
                                  "Needs",
                                  <WorkOrderNeeds
                                    key="needs"
                                    needs={
                                      detail.needs.work_orders[b.label] ?? []
                                    }
                                  />,
                                ]
                              : sec.id === "integration-work-orders" &&
                                  dependsOnNothing(b.fields)
                                ? [
                                    fieldLabel("depends_on"),
                                    <span key="none" className="wait-note">
                                      nothing in this plan
                                    </span>,
                                  ]
                                : undefined
                          }
                        />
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
                                Open the {typeName(detail.child_type ?? "")}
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
                </Fragment>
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
          {coverageGroups(detail.coverage).map((g) => (
            // Open only with a gap: a full list is a fact to check, not to read.
            <details key={g.section} open={g.named < g.total}>
              <summary>
                <h3 style={{ display: "inline" }}>
                  Coverage of {g.section}: {g.named} of {g.total} named
                </h3>
              </summary>
              <table>
                <thead>
                  <tr>
                    <th scope="col">{g.section}</th>
                    <th scope="col">Named by</th>
                  </tr>
                </thead>
                <tbody>
                  {g.rows.map((r) => (
                    <tr key={r.id}>
                      <th scope="row">
                        {r.name} <span className="id">{r.id}</span>
                      </th>
                      <td>
                        {r.claimedBy.length > 0
                          ? r.claimedBy.map((by, n) => (
                              <span key={by}>
                                {n > 0 && ", "}
                                {idLink(by)}
                              </span>
                            ))
                          : "nothing names it (gap)"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          ))}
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
                  disabled={blocked || why.trim() === ""}
                  title={
                    blockedWhy ??
                    (why.trim() === "" ? "Write a reason first." : undefined)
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
            disabled={blocked}
            title={blockedWhy}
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
            disabled={blocked || reason.trim() === ""}
            title={blockedWhy}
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
          <h2 id="items">Items</h2>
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
                    reviewHref={
                      project
                        ? `/projects/${project.id}/plans#${PART}`
                        : undefined
                    }
                    answerWhy={answerWhy}
                    landed={landed === `item-${item.id}`}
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
          <h2 id="ratify">Ratify</h2>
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
          {detail.run?.verb === "research"
            ? "Write the draft"
            : detail.run?.state === "failed"
              ? "Retry"
              : "Draft again"}
        </button>
      )}
    </main>
  );
}
