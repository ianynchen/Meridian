"use client";

import { useEffect, useRef, useState } from "react";
import { errorDetail } from "@/lib/generated/client";
import {
  type Answers,
  agreementText,
  answers,
  change,
  FILTERS,
  formText,
  isEmpty,
  notSure,
  promptText,
  type Quality,
  type Result,
  resultsOf,
  usefulText,
} from "../../lib/reviewQuality";
import {
  type Correction,
  readQuality,
  saveAnswer,
} from "../../lib/reviewQualityApi";
import { Ask } from "../systems/Ask";
import { ChangeForm } from "./ChangeForm";
import { CountsTable } from "./CountsTable";
import { type Act, ResultRow } from "./ResultRow";

/** What is open: one at a time. A result can be in two lists, so `list` says which. `state` has
 * the answers of the form Change; without it the question "Remove it?" is open. */
type Box = { list: string; id: string; state?: Answers };

const NO_FAILURE = { list: "", id: "", text: "" };
/** How many results show at first, and how many more on request. */
const PAGE = 50;

/** The report of one document type, and the owner's answers in place of the agent's. It makes
 * all the calls; a write reads the report again. */
export function Report({
  docType,
  filter,
  busy,
  onFilter,
  onBusy: setBusy,
}: {
  docType: string;
  filter: string;
  /** An answer is being saved. The page holds it: another type would hide a refusal. */
  busy: boolean;
  onFilter: (filter: string) => void;
  onBusy: (busy: boolean) => void;
}) {
  const [data, setData] = useState<Quality | null>(null);
  const [readError, setReadError] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [box, setBox] = useState<Box | null>(null);
  // a refusal shows where the act was: at its row, or in the open form
  const [failed, setFailed] = useState(NO_FAILURE);
  const opener = useRef<HTMLElement | null>(null);
  const refocus = useRef("");
  const first = useRef<HTMLElement | null>(null);

  useEffect(() => {
    let live = true; // a late answer must not show under another type
    readQuality(docType)
      .then(({ data: read, error }) => {
        if (!live) return;
        if (read) setData(read);
        else setReadError(errorDetail(error));
      })
      .catch((e: unknown) => live && setReadError(String(e)));
    return () => {
      live = false;
    };
  }, [docType]);

  // The focus goes back to the opener once it is on again; when its row has left, to the
  // heading of the list, and to the title when the list has left too.
  useEffect(() => {
    if (!refocus.current || box !== null || busy) return;
    const list = refocus.current;
    refocus.current = "";
    const target = opener.current?.isConnected
      ? opener.current
      : (document.getElementById(list) ?? document.getElementById("title"));
    target?.focus();
  }, [box, busy]);

  // The first control of a form that has just opened takes the focus.
  const openKey = box && box.list + box.id;
  useEffect(() => {
    if (openKey) first.current?.focus();
  }, [openKey]);

  function close(list: string) {
    setBox(null);
    setFailed(NO_FAILURE);
    refocus.current = list;
  }

  // After Show more the focus goes to the first new result.
  useEffect(() => {
    if (limit > PAGE)
      document
        .querySelector<HTMLElement>(
          `#results ~ ul > li:nth-child(${limit - PAGE + 1}) a`,
        )
        ?.focus();
  }, [limit]);

  /** Save an answer. A refusal keeps the form open; a saved answer closes it. */
  async function save(list: string, r: Result, answer: Correction) {
    setBusy(true);
    setFailed(NO_FAILURE);
    const done = await saveAnswer(docType, r.id, answer);
    if (done.quality) setData(done.quality);
    if (done.saved) close(list);
    if (done.error) setFailed({ list, id: r.id, text: done.error });
    setBusy(false);
  }

  const off = busy || box !== null;

  function rows(list: string, results: Result[], acts: (r: Result) => Act[]) {
    return (
      <ul className="projects">
        {results.map((r) => {
          const open = box?.list === list && box.id === r.id ? box : null;
          const error =
            failed.list === list && failed.id === r.id ? failed.text : "";
          return (
            <ResultRow
              key={r.id}
              r={r}
              touched={(data?.results ?? []).filter(
                (t) =>
                  t.view === "raised" && r.threads.includes(t.thread_id ?? ""),
              )}
              acts={acts(r)}
              off={off}
              error={open ? "" : error}
            >
              {open && !open.state && (
                <Ask
                  title="Remove it?"
                  act="Remove"
                  busy={busy}
                  holdsFocus
                  error={error}
                  onAct={() => save(list, r, { need: "nothing" })}
                  onCancel={() => close(list)}
                >
                  <p>It leaves this page. You cannot bring it back.</p>
                </Ask>
              )}
              {open?.state && (
                <ChangeForm
                  state={open.state}
                  busy={busy}
                  error={error}
                  onChange={(state) => setBox({ ...open, state })}
                  onFirst={(el) => {
                    first.current = el;
                  }}
                  onSubmit={() => save(list, r, change(r, open.state ?? {}))}
                  onCancel={() => close(list)}
                />
              )}
            </ResultRow>
          );
        })}
      </ul>
    );
  }

  const right = (list: string, r: Result): Act => ({
    label: "Right",
    run: (from) => {
      opener.current = from;
      refocus.current = list; // the button is off while it runs, so it loses the focus
      save(list, r, { right: true });
    },
  });
  const open =
    (list: string, r: Result, state?: Answers) => (from: HTMLElement) => {
      opener.current = from;
      setFailed(NO_FAILURE);
      setBox({ list, id: r.id, state });
    };
  const edit = (list: string, r: Result): Act => ({
    label: "Change",
    run: open(list, r, answers(r)),
  });
  const notReal =
    (list: string) =>
    (r: Result): Act[] => [{ label: "Not a real one", run: open(list, r) }];

  function show(next: string) {
    onFilter(next);
    setLimit(PAGE);
  }

  function showItems(form: string) {
    show(form);
    document.getElementById("results")?.focus();
  }

  if (!data)
    return readError ? (
      <p role="alert">{readError}</p>
    ) : (
      <p className="lead">Reading the results…</p>
    );
  if (isEmpty(data))
    return (
      <p className="lead">
        No results for this document type yet. The first result comes when the
        next review of such a document starts, or when you ratify it.
      </p>
    );

  const unsure = notSure(data.results);
  const shown = resultsOf(data.results, filter);
  const undecided = data.rows.reduce((sum, r) => sum + r.not_decided, 0);
  const agreement = agreementText(data.agreement);
  const frequent = data.most_frequent;
  // a form is in the list only while it is the filter
  const filters = FILTERS.some((f) => f.value === filter)
    ? FILTERS
    : [...FILTERS, { value: filter, label: formText(filter) }];
  return (
    <>
      {!data.verified && (
        <p className="note">
          <strong>Not verified yet:</strong> these results were not compared
          with your answers.
        </p>
      )}
      {data.rows.length > 0 && (
        <>
          <CountsTable
            caption="Items by review"
            first="Round"
            rows={data.rows.map((r) => ({
              id: r.name,
              name: r.name,
              counts: r,
              missed: r.missed,
            }))}
          />
          <div className="notes">
            <p>
              <strong>Bad question:</strong> a correction is enough, the
              question is for the wrong person, or it has no options.
            </p>
            <p>
              <strong>Missed:</strong> somebody found the problem after the
              review, and the review could have seen it. Most misses show only
              when a later document finds them, so this number is late and too
              low.
            </p>
            {undecided > 0 && (
              <p>
                <strong>Not in the counts:</strong> {undecided}{" "}
                {undecided === 1 ? "item" : "items"} where it is not clear what
                is needed.
              </p>
            )}
          </div>
        </>
      )}
      {frequent && (
        <p className="note">
          <strong>Most frequent fault:</strong> {formText(frequent.form)} (
          {frequent.count}).{" "}
          <button
            type="button"
            className="small"
            disabled={off}
            onClick={() => showItems(frequent.form)}
          >
            Show items
          </button>
        </p>
      )}
      {agreement && <p className="note">{agreement}</p>}

      {data.prompts.length > 0 && (
        <>
          <h2>By prompt</h2>
          <CountsTable
            caption="Items by prompt"
            first="Prompt"
            rows={data.prompts.map((p) => ({
              id: JSON.stringify([
                p.verb,
                p.prompt,
                p.version,
                p.hash,
                p.declaration,
                p.model,
              ]),
              name: promptText(p),
              sub:
                p.declaration === null
                  ? p.model
                  : `declaration ${p.declaration}, ${p.model}`,
              counts: p,
              useful: usefulText(p.useful, p.useful_percent),
            }))}
          />
        </>
      )}

      {data.not_asked.length > 0 && (
        <>
          <h2 id="not-asked" tabIndex={-1}>
            Not asked ({data.not_asked.length})
          </h2>
          <p className="lead">
            Decisions that a document needs and that its review did not ask for.
          </p>
          {rows("not-asked", data.not_asked, notReal("not-asked"))}
        </>
      )}

      {data.later_text.length > 0 && (
        <>
          <h2 id="later-text" tabIndex={-1}>
            Text for a later document ({data.later_text.length})
          </h2>
          <p className="lead">
            Text that decides something that a later document must decide.
          </p>
          {rows("later-text", data.later_text, notReal("later-text"))}
        </>
      )}

      {unsure.length > 0 && (
        <>
          <h2 id="not-sure" tabIndex={-1}>
            Not sure ({unsure.length})
          </h2>
          <p className="lead">
            The agent is not sure of these answers. Your answer helps, but
            nothing waits for it.
          </p>
          {rows("not-sure", unsure, (r) => [
            right("not-sure", r),
            edit("not-sure", r),
          ])}
        </>
      )}

      <h2 id="results" tabIndex={-1}>
        Results ({shown.length})
      </h2>
      <div className="filters">
        <label>
          Show
          <select
            value={filter}
            disabled={off}
            onChange={(e) => show(e.target.value)}
          >
            {filters.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {shown.length === 0 ? (
        <p className="lead">No result matches.</p>
      ) : (
        rows("results", shown.slice(0, limit), (r) => [edit("results", r)])
      )}
      {shown.length > limit && (
        <p className="note">
          <button
            type="button"
            disabled={off}
            onClick={() => setLimit(limit + PAGE)}
          >
            Show more
          </button>{" "}
          <span className="sys-meta">
            {limit} of {shown.length} results
          </span>
        </p>
      )}
    </>
  );
}
