"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import { createApi, errorDetail } from "@/lib/generated/client";

/** The new-project form: a project starts with a product brief, and Meridian makes its PRD
 * from it. Plain inputs, no editor (DEC-0011). */
export default function NewDocumentPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      const { data, error: apiError } = await createApi().POST("/documents", {
        body: {
          title: String(form.get("title")),
          prefix: String(form.get("prefix")),
          brief_problem: String(form.get("brief_problem")),
          brief_proposal: String(form.get("brief_proposal")),
          sources: [], // shortcut: the form has no source or skip field yet (research.md §16)
        },
      });
      if (data) router.push(`/projects/${data.document_id}`);
      else setError(errorDetail(apiError));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main>
      <h1>New project</h1>
      <p>
        A project starts with a product brief. Meridian makes the PRD of the
        project from it.
      </p>
      <form onSubmit={submit}>
        <p>
          <label>
            Title <input name="title" required />
          </label>
        </p>
        <p>
          <label>
            Prefix (2–8 capitals or digits, first a capital){" "}
            <input name="prefix" required pattern="[A-Z][A-Z0-9]{1,7}" />
          </label>
        </p>
        <p>
          <label>
            The problem users face today
            <br />
            <textarea name="brief_problem" required rows={5} cols={60} />
          </label>
        </p>
        <p>
          <label>
            What we want to do
            <br />
            <textarea name="brief_proposal" required rows={5} cols={60} />
          </label>
        </p>
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={busy}>
          Submit
        </button>
      </form>
    </main>
  );
}
