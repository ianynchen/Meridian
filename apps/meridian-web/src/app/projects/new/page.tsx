"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { createApi, errorDetail } from "@/lib/generated/client";
import { newProject, readSystems, systemRefusal } from "@/lib/projectsApi";
import { SystemFields } from "./SystemFields";

/** The new-project form: a project starts with a product brief, and Meridian makes its PRD
 * from it. Plain inputs, no editor (DEC-0011). */
export default function NewDocumentPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [refusal, setRefusal] = useState("");
  const [busy, setBusy] = useState(false);
  const [choice, setChoice] = useState("");
  const [systems, setSystems] = useState<{ id: string; name: string }[]>([]);
  const [notRead, setNotRead] = useState(false);
  const name = useRef<HTMLInputElement>(null);

  useEffect(() => {
    readSystems().then(({ data }) => {
      if (data) setSystems(data.map((s) => s.system));
      else setNotRead(true);
    });
  }, []);

  function choose(next: string) {
    setChoice(next);
    setRefusal("");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = newProject(new FormData(event.currentTarget));
    setBusy(true);
    setError("");
    setRefusal("");
    try {
      const { data, error: apiError } = await createApi().POST("/documents", {
        body,
      });
      if (data) return router.push(`/projects/${data.document_id}`);
      const detail = errorDetail(apiError);
      if (systemRefusal(choice, detail)) {
        setRefusal(detail);
        name.current?.focus();
      } else setError(detail);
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
        A project is one piece of work on a system. It has one PRD, which
        Meridian writes from this brief.
      </p>
      <form className="new-project" onSubmit={submit}>
        <label>
          Title <input name="title" required />
        </label>
        <label>
          Prefix (2–8 capitals or digits, first a capital){" "}
          <input name="prefix" required pattern="[A-Z][A-Z0-9]{1,7}" />
        </label>
        <SystemFields
          systems={systems}
          notRead={notRead}
          choice={choice}
          onChoice={choose}
          refusal={refusal}
          nameRef={name}
        />
        <label>
          The problem users face today
          <textarea name="brief_problem" required rows={5} />
        </label>
        <label>
          What we want to do
          <textarea name="brief_proposal" required rows={5} />
        </label>
        {error && <p role="alert">{error}</p>}
        <button type="submit" className="solid" disabled={busy}>
          Submit
        </button>
      </form>
    </main>
  );
}
