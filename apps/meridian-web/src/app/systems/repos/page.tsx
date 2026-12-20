"use client";

import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { pollWhile, proposedName, runningLine } from "@/lib/systems";
import { Ask } from "../Ask";
import { SystemForm } from "../SystemForm";
import { useViewCounts, Views } from "../Views";
import { CheckForm } from "./CheckForm";
import { RepoTable } from "./RepoTable";
import { ScanConfirm } from "./ScanConfirm";

type Detail = components["schemas"]["ReposOut"];
type Repo = components["schemas"]["RepoOut"];

/** What is open in the page: one box at a time; while it is open, every opener is off. */
type Box =
  | { kind: "confirm" }
  | { kind: "repo"; repo: Repo | null }
  | { kind: "remove"; repo: Repo }
  | { kind: "check"; repo: Repo };

const POLL_MS = 3000;

/** The Repos view of Systems: the registered repos, their states and documents, and the
 * one Scan button. The API decides every state and whether Scan is on; the page reads it
 * again every 3 s while a repo is queued or scanning, or its check command is being
 * proposed. Opening the page starts no scan. */
export default function ReposPage() {
  const [written, setWritten] = useState(0);
  const counts = useViewCounts(written);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [readError, setReadError] = useState("");
  const [box, setBox] = useState<Box | null>(null);
  const [busy, setBusy] = useState(false);
  const [boxError, setBoxError] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const refocus = useRef(false);
  const status = useRef<HTMLParagraphElement>(null);
  const addRepo = useRef<HTMLButtonElement>(null);

  /** Read the repos; true when the read gave an answer. */
  async function read(): Promise<boolean> {
    try {
      const { data, error: apiError } = await createApi().GET("/repos");
      if (data) {
        setDetail(data);
        setReadError("");
        return true;
      }
      setReadError(errorDetail(apiError));
    } catch (e) {
      setReadError(String(e));
    }
    return false;
  }
  // biome-ignore lint/correctness/useExhaustiveDependencies: read once, when the page opens
  useEffect(() => {
    read();
  }, []);
  // A new answer sets the next read; a failed read tries again after the same wait.
  // biome-ignore lint/correctness/useExhaustiveDependencies: each new answer sets the next read
  useEffect(() => {
    if (!detail || !pollWhile(detail)) return;
    let live = true; // a read that ends after the page is left sets no new timer
    let timer: ReturnType<typeof setTimeout>;
    const again = () =>
      read().then((ok) => {
        if (!ok && live) timer = setTimeout(again, POLL_MS);
      });
    timer = setTimeout(again, POLL_MS);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [detail]);

  /** Open a box; `from` is the button that opened it (Safari does not focus a clicked
   * button, so the active element cannot tell). */
  function open(b: Box, from: HTMLElement) {
    opener.current = from;
    setBoxError("");
    setBox(b);
  }

  /** Close the box; the focus goes back to its opener once the opener is on again. */
  function close() {
    setBox(null);
    setBoxError("");
    refocus.current = true;
  }
  // After a change the opener is on only when `busy` ends too, in a later render than a
  // timer could wait for; so the focus moves in the render where both have ended.
  useEffect(() => {
    if (refocus.current && box === null && !busy) {
      refocus.current = false;
      opener.current?.focus();
    }
  }, [box, busy]);

  /** Run one change; on success close the box and read the repos again. */
  async function act(
    call: () => Promise<{ error?: unknown; response: Response }>,
    after: () => void = () => {
      close();
      read();
    },
  ) {
    setBusy(true);
    setBoxError("");
    setError("");
    try {
      const { error: apiError, response } = await call();
      if (response.ok) {
        after();
        setWritten((n) => n + 1); // the view counts read again
      } else (box ? setBoxError : setError)(errorDetail(apiError));
    } catch (e) {
      (box ? setBoxError : setError)(String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!detail)
    return (
      <main>
        {readError ? (
          <p role="alert">{readError}</p>
        ) : (
          <p className="lead">Reading the repos…</p>
        )}
      </main>
    );

  const { scan_button: scan, sextant_version: version } = detail;
  const scanWhy = [scan.on ? null : scan.why, version && `Sextant ${version}`]
    .filter(Boolean)
    .join(" · ");
  const repoBox = box?.kind === "repo" ? box : null;
  const off = busy || box !== null;

  return (
    <main>
      <div className="head">
        <h1>Systems</h1>
        <div className="act">
          {scanWhy && (
            <span className="sys-meta" id="scan-why">
              {scanWhy}
            </span>
          )}
          <button
            type="button"
            className="solid"
            disabled={!scan.on || off}
            aria-describedby={scan.on ? undefined : "scan-why"}
            onClick={(e) => open({ kind: "confirm" }, e.currentTarget)}
          >
            Scan
          </button>
        </div>
      </div>
      <Views current="repos" counts={counts} />
      <p className="lead">
        Each repo is registered one time. Sextant scans it and finds its
        modules.
      </p>

      {box?.kind === "confirm" && (
        <ScanConfirm
          detail={detail}
          busy={busy}
          error={boxError}
          onScan={() =>
            act(
              () => createApi().POST("/repos/scan"),
              () => {
                setBox(null);
                read();
                // Scan is off now: the status line says what runs
                setTimeout(() => status.current?.focus());
              },
            )
          }
          onCancel={close}
        />
      )}
      {/* always there, so a screen reader announces the text put in it */}
      <p
        className="sys-meta status-line"
        role="status"
        ref={status}
        tabIndex={-1}
      >
        {runningLine(detail)}
      </p>
      {readError && <p role="alert">{readError}</p>}
      {error && <p role="alert">{error}</p>}

      <section aria-labelledby="repos-h">
        <h2 id="repos-h">Repos</h2>
        {detail.repos.length === 0 ? (
          <p className="lead">
            No repos yet. Add a repo, so Sextant can scan it.
          </p>
        ) : (
          <RepoTable
            repos={detail.repos}
            busy={off}
            onEdit={(repo, from) => open({ kind: "repo", repo }, from)}
            onRemove={(repo, from) => open({ kind: "remove", repo }, from)}
            onCheck={(repo, from) => open({ kind: "check", repo }, from)}
          />
        )}
        {/* stays mounted while its form is open, so Cancel can give the focus back */}
        <button
          type="button"
          ref={addRepo}
          hidden={repoBox?.repo === null}
          disabled={off}
          onClick={(e) => open({ kind: "repo", repo: null }, e.currentTarget)}
        >
          Add a repo
        </button>
        {box?.kind === "remove" && (
          <Ask
            title={`Remove ${box.repo.name}?`}
            act="Remove"
            busy={busy}
            error={boxError}
            onAct={() =>
              act(
                () =>
                  createApi().DELETE("/repos/{repo_id}", {
                    params: { path: { repo_id: box.repo.id } },
                  }),
                () => {
                  // its Remove button is gone: the focus goes to "Add a repo"
                  opener.current = addRepo.current;
                  close();
                  read();
                },
              )
            }
            onCancel={close}
          >
            <p>Its modules and their documents are deleted too.</p>
          </Ask>
        )}
        {box?.kind === "check" && (
          <CheckForm
            repo={box.repo}
            busy={busy}
            error={boxError}
            onConfirm={(body) =>
              act(() =>
                createApi().PUT("/repos/{repo_id}/check", {
                  params: { path: { repo_id: box.repo.id } },
                  body,
                }),
              )
            }
            onCancel={close}
          />
        )}
        {repoBox && (
          <SystemForm
            title={repoBox.repo ? "Edit the repo" : "Add a repo"}
            fields={[
              {
                name: "url",
                label: "URL",
                value: repoBox.repo?.url ?? "",
                required: true,
                hint: "An https:// URL for a public repo, or an SSH URL (git@host:path) for a private repo.",
              },
              {
                name: "name",
                label: "Name",
                value: repoBox.repo?.name ?? "",
                hint: "Short and stable: the TDD names the repo by it.",
                proposed: (v) => proposedName(v.url),
              },
              {
                name: "branch",
                label: "Branch",
                value: repoBox.repo?.branch ?? "main",
                required: true,
              },
              {
                name: "issues_url",
                label: "Issues link",
                value: repoBox.repo?.issues_url ?? "",
                hint: "Where the work orders of this repo go.",
              },
            ]}
            submit={repoBox.repo ? "Save" : "Add the repo"}
            busy={busy}
            error={boxError}
            onSubmit={(v) => {
              const body = {
                url: v.url,
                name: v.name,
                branch: v.branch,
                issues_url: v.issues_url || null,
              };
              const repo = repoBox.repo;
              act(() =>
                repo
                  ? createApi().PUT("/repos/{repo_id}", {
                      params: { path: { repo_id: repo.id } },
                      body,
                    })
                  : createApi().POST("/repos", { body }),
              );
            }}
            onCancel={close}
          />
        )}
      </section>
    </main>
  );
}
