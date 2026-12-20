"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { linkText } from "@/lib/systems";
import { Ask } from "../Ask";
import { SystemForm } from "../SystemForm";

type Detail = components["schemas"]["SystemDetailOut"];

// Task 9 replaces this page: it shows only the name, the facts line and the member names.
/** One system: its name, issues link, Edit, Delete, and its modules as a plain list. */
export default function SystemPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [readError, setReadError] = useState("");
  const [box, setBox] = useState<"edit" | "delete" | null>(null);
  const [busy, setBusy] = useState(false);
  const [boxError, setBoxError] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const path = { params: { path: { system_id: id } } };

  function read() {
    createApi()
      .GET("/systems/{system_id}", path)
      .then(({ data, error: apiError }) => {
        if (data) {
          setDetail(data);
          setReadError("");
        } else setReadError(errorDetail(apiError));
      })
      .catch((e: unknown) => setReadError(String(e)));
  }
  // biome-ignore lint/correctness/useExhaustiveDependencies: read again only when the id changes
  useEffect(read, [id]);

  function open(b: "edit" | "delete", from: HTMLElement) {
    opener.current = from;
    setBoxError("");
    setBox(b);
  }
  function close() {
    setBox(null);
    setBoxError("");
    setTimeout(() => opener.current?.focus());
  }

  /** Run one change; on success run `after`, else show the refusal in the box. */
  async function act(
    call: () => Promise<{ error?: unknown; response: Response }>,
    after: () => void,
  ) {
    setBusy(true);
    setBoxError("");
    try {
      const { error: apiError, response } = await call();
      if (response.ok) after();
      else setBoxError(errorDetail(apiError));
    } catch (e) {
      setBoxError(String(e));
    } finally {
      setBusy(false);
    }
  }

  const crumb = (
    <p className="crumb">
      <Link href="/systems">Systems</Link>
    </p>
  );
  if (!detail)
    return (
      <main>
        {crumb}
        {readError ? (
          <p role="alert">{readError}</p>
        ) : (
          <p className="lead">Reading the system…</p>
        )}
      </main>
    );

  const { system, members } = detail;
  const off = busy || box !== null;

  return (
    <main>
      {crumb}
      <div className="head">
        <h1>{system.name}</h1>
      </div>
      <div className="facts">
        <span>
          <strong>Issues</strong>{" "}
          {system.issues_url ? (
            <a href={system.issues_url}>{linkText(system.issues_url)}</a>
          ) : (
            "none"
          )}
        </span>
        <span>
          <button
            type="button"
            className="small"
            disabled={off}
            onClick={(e) => open("edit", e.currentTarget)}
          >
            Edit
          </button>
          <button
            type="button"
            className="small"
            disabled={off}
            onClick={(e) => open("delete", e.currentTarget)}
          >
            Delete
          </button>
        </span>
      </div>

      {box === "edit" && (
        <SystemForm
          title="Edit the system"
          fields={[
            { name: "name", label: "Name", value: system.name, required: true },
            {
              name: "issues_url",
              label: "Issues link",
              value: system.issues_url ?? "",
              hint: "Where the work orders of its modules go.",
            },
          ]}
          submit="Save"
          busy={busy}
          error={boxError}
          onSubmit={(v) =>
            act(
              () =>
                createApi().PUT("/systems/{system_id}", {
                  ...path,
                  body: { name: v.name, issues_url: v.issues_url || null },
                }),
              () => {
                close();
                read();
              },
            )
          }
          onCancel={close}
        />
      )}
      {box === "delete" && (
        <Ask
          title={`Delete ${system.name}?`}
          act="Delete"
          busy={busy}
          error={boxError}
          onAct={() =>
            act(
              () => createApi().DELETE("/systems/{system_id}", path),
              () => router.push("/systems"),
            )
          }
          onCancel={close}
        >
          <p>Its modules stay; only the list is deleted.</p>
        </Ask>
      )}
      {readError && <p role="alert">{readError}</p>}

      <ul>
        {members.map((m) => (
          <li key={m.module.id}>{m.module.name}</li>
        ))}
      </ul>
    </main>
  );
}
