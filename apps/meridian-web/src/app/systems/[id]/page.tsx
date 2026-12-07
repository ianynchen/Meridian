"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { pollWhile, runningLine } from "@/lib/systems";
import { SystemForm } from "../SystemForm";
import { RepoTable } from "./RepoTable";
import { ScanConfirm } from "./ScanConfirm";

type Detail = components["schemas"]["SystemDetailOut"];
type Repo = components["schemas"]["RepoOut"];

/** What is open in the page: one box at a time. */
type Box =
  | { kind: "edit" }
  | { kind: "delete" }
  | { kind: "confirm" }
  | { kind: "repo"; repo: Repo | null };

const POLL_MS = 3000;

/** A system (spec "The pages"): its repos, their states and documents, and the one Scan
 * button. The API decides every state and whether Scan is on; the page reads it again
 * every 3 s while a repo is queued or scanning. */
export default function SystemPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [box, setBox] = useState<Box | null>(null);
  const [busy, setBusy] = useState(false);
  const [boxError, setBoxError] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const path = { params: { path: { system_id: id } } };

  function read() {
    createApi()
      .GET("/systems/{system_id}", path)
      .then(({ data, error: apiError }) => {
        if (data) setDetail(data);
        else setError(errorDetail(apiError));
      })
      .catch((e: unknown) => setError(String(e)));
  }
  // biome-ignore lint/correctness/useExhaustiveDependencies: read again only when the id changes
  useEffect(read, [id]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each new answer sets the next read
  useEffect(() => {
    if (!detail || !pollWhile(detail)) return;
    const timer = setTimeout(read, POLL_MS);
    return () => clearTimeout(timer);
  }, [detail]);

  /** Open a box; `from` is the button that opened it (Safari does not focus a clicked
   * button, so the active element cannot tell). */
  function open(b: Box, from: HTMLElement) {
    opener.current = from;
    setBoxError("");
    setBox(b);
  }

  /** Close the box; its opener is on again before the focus goes back to it. */
  function close() {
    setBox(null);
    setBoxError("");
    setTimeout(() => opener.current?.focus());
  }

  /** Run one change; on success close the box and read the system again. */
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
      if (response.ok) after();
      else (box ? setBoxError : setError)(errorDetail(apiError));
    } catch (e) {
      (box ? setBoxError : setError)(String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!detail)
    return (
      <main>
        <p className="crumb">
          <Link href="/systems">Systems</Link>
        </p>
        {error ? (
          <p role="alert">{error}</p>
        ) : (
          <p className="lead">Reading the system and its repos…</p>
        )}
      </main>
    );

  const { system, scan_button: scan, sextant_version: version } = detail;
  const scanWhy = [scan.on ? null : scan.why, version && `Sextant ${version}`]
    .filter(Boolean)
    .join(" · ");
  const repoBox = box?.kind === "repo" ? box : null;

  return (
    <main>
      <p className="crumb">
        <Link href="/systems">Systems</Link>
      </p>
      <div className="head">
        <h1>{system.name}</h1>
        <div className="act">
          {scanWhy && (
            <span className="sys-meta" id="scan-why">
              {scanWhy}
            </span>
          )}
          <button
            type="button"
            className="solid"
            disabled={!scan.on || busy || box?.kind === "confirm"}
            aria-describedby={scan.on ? undefined : "scan-why"}
            onClick={(e) => open({ kind: "confirm" }, e.currentTarget)}
          >
            Scan
          </button>
        </div>
      </div>
      <dl className="facts">
        <div>
          <dt>Issues</dt>
          <dd>
            {system.issues_url ? (
              <a href={system.issues_url}>
                {system.issues_url.replace(/^https?:\/\//, "")}
              </a>
            ) : (
              "none"
            )}
          </dd>
        </div>
        <div className="edit">
          <button
            type="button"
            disabled={busy || box !== null}
            onClick={(e) => open({ kind: "edit" }, e.currentTarget)}
          >
            Edit
          </button>
          <button
            type="button"
            disabled={busy || box !== null}
            onClick={(e) => open({ kind: "delete" }, e.currentTarget)}
          >
            Delete
          </button>
        </div>
      </dl>

      {box?.kind === "edit" && (
        <SystemForm
          title="Edit the system"
          fields={[
            { name: "name", label: "Name", value: system.name, required: true },
            {
              name: "issues_url",
              label: "Issues link",
              value: system.issues_url ?? "",
              hint: "Where the work orders of its repos go. A repo can have its own link.",
            },
          ]}
          submit="Save"
          busy={busy}
          error={boxError}
          onSubmit={(v) =>
            act(() =>
              createApi().PUT("/systems/{system_id}", {
                ...path,
                body: { name: v.name, issues_url: v.issues_url || null },
              }),
            )
          }
          onCancel={close}
        />
      )}
      {box?.kind === "delete" && (
        <section className="queue-box" aria-label={`Delete ${system.name}`}>
          <p>
            <strong>Delete {system.name}?</strong> Its repos and their documents
            are deleted too.
          </p>
          {boxError && <p role="alert">{boxError}</p>}
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              act(
                () => createApi().DELETE("/systems/{system_id}", path),
                () => router.push("/systems"),
              )
            }
          >
            Delete
          </button>
          <button type="button" onClick={close}>
            Cancel
          </button>
        </section>
      )}
      {box?.kind === "confirm" && (
        <>
          <ScanConfirm
            detail={detail}
            busy={busy}
            onScan={() =>
              act(
                () => createApi().POST("/systems/{system_id}/scan", path),
                () => {
                  setBox(null);
                  read();
                },
              )
            }
            onCancel={close}
          />
          {boxError && <p role="alert">{boxError}</p>}
        </>
      )}
      {/* always there, so a screen reader announces the text put in it */}
      <p className="sys-meta status-line" role="status">
        {runningLine(detail)}
      </p>
      {error && <p role="alert">{error}</p>}

      <section aria-labelledby="repos-h">
        <h2 id="repos-h">Repos</h2>
        {detail.repos.length === 0 ? (
          <p className="lead">
            No repos yet. Add the repos of this system, so Sextant can scan
            them.
          </p>
        ) : (
          <RepoTable
            systemId={system.id}
            repos={detail.repos}
            busy={busy || box !== null}
            onEdit={(repo, from) => open({ kind: "repo", repo }, from)}
            onRemove={(repo) =>
              act(() =>
                createApi().DELETE("/systems/{system_id}/repos/{repo_id}", {
                  params: { path: { system_id: id, repo_id: repo.id } },
                }),
              )
            }
          />
        )}
        {repoBox ? (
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
                name: "branch",
                label: "Branch",
                value: repoBox.repo?.branch ?? "main",
                required: true,
              },
              {
                name: "issues_url",
                label: "Issues link",
                value: repoBox.repo?.issues_url ?? "",
                hint: "Leave it empty to use the system's link.",
              },
            ]}
            submit={repoBox.repo ? "Save" : "Add the repo"}
            busy={busy}
            error={boxError}
            onSubmit={(v) => {
              const body = {
                url: v.url,
                branch: v.branch,
                issues_url: v.issues_url || null,
              };
              const repo = repoBox.repo;
              act(() =>
                repo
                  ? createApi().PUT("/systems/{system_id}/repos/{repo_id}", {
                      params: { path: { system_id: id, repo_id: repo.id } },
                      body,
                    })
                  : createApi().POST("/systems/{system_id}/repos", {
                      ...path,
                      body,
                    }),
              );
            }}
            onCancel={close}
          />
        ) : (
          <button
            type="button"
            disabled={busy || box !== null}
            onClick={(e) => open({ kind: "repo", repo: null }, e.currentTarget)}
          >
            Add a repo
          </button>
        )}
      </section>
    </main>
  );
}
