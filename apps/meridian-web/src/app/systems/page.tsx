"use client";

import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { SystemForm } from "./SystemForm";
import { SystemItem } from "./SystemItem";
import { useViewCounts, Views } from "./Views";

type Overview = components["schemas"]["SystemOverviewOut"];

const ABOUT = "A system is a list of modules that you choose.";

/** The systems list: each system with its tags and a line of its modules. The API gives
 * the tags; opening the page runs no Git and no scan. */
export default function SystemsPage() {
  const [written, setWritten] = useState(0);
  const counts = useViewCounts(written);
  const [list, setList] = useState<Overview[] | null>(null);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState("");
  const add = useRef<HTMLButtonElement>(null);

  function read() {
    createApi()
      .GET("/systems")
      .then(({ data, error: apiError }) => {
        if (data) setList(data);
        else setError(errorDetail(apiError));
      })
      .catch((e: unknown) => setError(String(e)));
  }
  useEffect(read, []);

  function close() {
    setAdding(false);
    setFormError("");
    setTimeout(() => add.current?.focus());
  }

  async function onAdd(values: Record<string, string>) {
    setBusy(true);
    setFormError("");
    try {
      const { data, error: apiError } = await createApi().POST("/systems", {
        body: { name: values.name, issues_url: values.issues_url || null },
      });
      if (data) {
        close();
        read();
        setWritten((n) => n + 1); // the view counts read again
      } else setFormError(errorDetail(apiError));
    } catch (e) {
      setFormError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function onConfirm(id: string) {
    setBusy(true);
    setError("");
    try {
      const { response, error: apiError } = await createApi().POST(
        "/systems/{system_id}/confirm",
        { params: { path: { system_id: id } } },
      );
      if (response.ok) {
        read();
        setWritten((n) => n + 1);
      } else setError(errorDetail(apiError));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main>
      <div className="head">
        <h1>Systems</h1>
        <div className="act">
          <button
            type="button"
            className="solid"
            ref={add}
            disabled={adding}
            onClick={() => setAdding(true)}
          >
            Add a system
          </button>
        </div>
      </div>
      <Views current="systems" counts={counts} />
      {error && <p role="alert">{error}</p>}
      {list === null && !error && <p className="lead">Loading…</p>}
      {list?.length === 0 && <p className="lead">No systems yet. {ABOUT}</p>}
      {list && list.length > 0 && <p className="lead">{ABOUT}</p>}
      {adding && (
        <SystemForm
          title="Add a system"
          fields={[
            { name: "name", label: "Name", value: "", required: true },
            {
              name: "issues_url",
              label: "Issues link",
              value: "",
              hint: "Where the work orders of its modules go. A repo can have its own link.",
            },
          ]}
          submit="Add the system"
          busy={busy}
          error={formError}
          onSubmit={onAdd}
          onCancel={close}
        />
      )}
      {list && list.length > 0 && (
        <ul className="projects">
          {list.map((s) => (
            <SystemItem
              key={s.system.id}
              s={s}
              busy={busy}
              onConfirm={() => onConfirm(s.system.id)}
            />
          ))}
        </ul>
      )}
    </main>
  );
}
