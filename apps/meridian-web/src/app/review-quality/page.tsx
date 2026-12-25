"use client";

import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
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
  TYPES,
  typeLabel,
  usefulText,
} from "../../lib/reviewQuality";
import { ChangeForm } from "./ChangeForm";
import { CountsTable } from "./CountsTable";
import { type Act, ResultRow } from "./ResultRow";

type Correction = components["schemas"]["CorrectionIn"];

/** The open form: one at a time. A result can be in two lists, so `list` says which. */
type Box = { list: string; id: string; state: Answers };

const readQuality = (docType: string) =>
  createApi().GET("/review-quality", {
    params: { query: { doc_type: docType } },
  });

/** What the reviews of one document type were worth, and the owner's answers in place of the
 * agent's. The page makes all the calls; a write reads the report again. */
export default function ReviewQualityPage() {
  const [docType, setDocType] = useState<string>(TYPES[0]);
  const [data, setData] = useState<Quality | null>(null);
  const [readError, setReadError] = useState("");
  const [filter, setFilter] = useState("all");
  const [box, setBox] = useState<Box | null>(null);
  const [busy, setBusy] = useState(false);
  // a refusal shows where the act was: at its row, or in the open form
  const [failed, setFailed] = useState({ list: "", id: "", text: "" });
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

  function choose(type: string) {
    setDocType(type);
    setData(null);
    setReadError("");
    setFilter("all");
    setFailed({ list: "", id: "", text: "" });
  }

  function close(list: string) {
    setBox(null);
    setFailed({ list: "", id: "", text: "" });
    refocus.current = list;
  }

  /** Save an answer; when it is saved the report is read again and the form closes. */
  async function save(list: string, r: Result, body: Correction) {
    const fail = (text: string) => setFailed({ list, id: r.id, text });
    setBusy(true);
    fail("");
    try {
      const { error } = await createApi().PUT(
        "/review-quality/{appraisal_id}/correction",
        { params: { path: { appraisal_id: r.id } }, body },
      );
      if (error) return fail(errorDetail(error));
      const { data: read, error: readErr } = await readQuality(docType);
      if (!read) return fail(errorDetail(readErr));
      setData(read);
      close(list);
    } catch (e) {
      fail(String(e));
    } finally {
      setBusy(false);
    }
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
              {open && (
                <ChangeForm
                  state={open.state}
                  busy={busy}
                  error={error}
                  onChange={(state) => setBox({ ...open, state })}
                  onFirst={(el) => {
                    first.current = el;
                  }}
                  onSubmit={() =>
                    save(list, r, {
                      right: false,
                      ...change(answers(r), open.state),
                    })
                  }
                  onCancel={() => close(list)}
                />
              )}
            </ResultRow>
          );
        })}
      </ul>
    );
  }

  const send =
    (list: string, r: Result, body: Correction) => (from: HTMLElement) => {
      opener.current = from;
      refocus.current = list; // the button is off while it runs, so it loses the focus
      save(list, r, body);
    };
  const right = (list: string, r: Result): Act => ({
    label: "Right",
    run: send(list, r, { right: true }),
  });
  const notReal =
    (list: string) =>
    (r: Result): Act[] => [
      {
        label: "Not a real one",
        run: send(list, r, { right: false, need: "nothing" }),
      },
    ];
  const edit = (list: string, r: Result): Act => ({
    label: "Change",
    run: (from) => {
      opener.current = from;
      setFailed({ list: "", id: "", text: "" });
      setBox({ list, id: r.id, state: answers(r) });
    },
  });

  function showItems(form: string) {
    setFilter(form);
    document.getElementById("results")?.focus();
  }

  const head = (
    <>
      <div className="head">
        <h1 id="title" tabIndex={-1}>
          Review quality
        </h1>
        <div className="act">
          <label>
            Document type
            <select
              value={docType}
              disabled={off}
              onChange={(e) => choose(e.target.value)}
            >
              {TYPES.map((t) => (
                <option key={t} value={t}>
                  {typeLabel(t)}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>
      <p className="lead">
        An agent looks back at each review and each draft. It says which items
        were useful, which were not, and what the review missed.
      </p>
    </>
  );
  if (!data)
    return (
      <main className="quality-page">
        {head}
        {readError ? (
          <p role="alert">{readError}</p>
        ) : (
          <p className="lead">Reading the results…</p>
        )}
      </main>
    );
  if (isEmpty(data))
    return (
      <main className="quality-page">
        {head}
        <p className="lead">
          No results for this document type yet. The first result comes when the
          next review of such a document starts, or when you ratify it.
        </p>
      </main>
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
    <main className="quality-page">
      {head}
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
            onChange={(e) => setFilter(e.target.value)}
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
        rows("results", shown, (r) => [edit("results", r)])
      )}
    </main>
  );
}
