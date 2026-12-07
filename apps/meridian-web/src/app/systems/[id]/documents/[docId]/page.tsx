"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { headings } from "@/lib/markdownToc";
import { displayUrl, exportName, scanTime } from "@/lib/systems";
import { Markdown } from "../../../Markdown";

type Doc = components["schemas"]["SystemDocumentOut"];

/** Save the document as `<name>.md` (`/` as `-`), as the document page's "Export as Markdown". */
function exportMarkdown(doc: Doc) {
  // made at the click: the document is not copied into the page on each render
  const url = URL.createObjectURL(
    new Blob([doc.markdown], { type: "text/markdown;charset=utf-8" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = exportName(doc.name);
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

const LANDED_MS = 2400; // the `.landed` animation's length

/** Mark the heading a contents link jumped to with `.landed` (DESIGN.md Motion), so the
 * owner sees where the jump ended; a second click starts the mark again. */
function land(slug: string) {
  const el = document.getElementById(slug);
  if (!el) return;
  el.classList.remove("landed");
  void el.offsetWidth; // a reflow, so the animation starts again
  el.classList.add("landed");
  clearTimeout(Number(el.dataset.landed));
  el.dataset.landed = String(
    window.setTimeout(() => el.classList.remove("landed"), LANDED_MS),
  );
}

/** A scanned document (spec "A document"): its scan line, a contents list of its `##` and
 * `###` headings, then its Markdown, with the Mermaid blocks drawn. */
function DocumentView() {
  const { id, docId } = useParams<{ id: string; docId: string }>();
  const repoId = useSearchParams().get("repo");
  const [doc, setDoc] = useState<Doc | null>(null);
  const [error, setError] = useState(repoId ? "" : "The link names no repo.");

  useEffect(() => {
    if (!repoId) return;
    // one read: the document names its system and repo (no `git ls-remote` per repo)
    createApi()
      .GET("/systems/{system_id}/repos/{repo_id}/documents/{doc_id}", {
        params: { path: { system_id: id, repo_id: repoId, doc_id: docId } },
      })
      .then(({ data, error: apiError }) =>
        data ? setDoc(data) : setError(errorDetail(apiError)),
      )
      .catch((e: unknown) => setError(String(e)));
  }, [id, docId, repoId]);

  const crumb = (
    <p className="crumb">
      <Link href="/systems">Systems</Link>
      {doc && (
        <>
          {" / "}
          <Link href={`/systems/${id}`}>{doc.system_name}</Link>
          {` / ${displayUrl(doc.repo_url)}`}
        </>
      )}
    </p>
  );
  if (!doc)
    return (
      <main>
        {crumb}
        {error ? (
          <p role="alert">{error}</p>
        ) : (
          <p className="lead">Reading the document…</p>
        )}
      </main>
    );

  const toc = headings(doc.markdown);
  return (
    <main>
      {crumb}
      <div className="head">
        <h1>{doc.name}</h1>
        <div className="act">
          <button
            type="button"
            className="solid"
            onClick={() => exportMarkdown(doc)}
          >
            Export as Markdown
          </button>
        </div>
      </div>
      <p className="scan-line">
        From <code>{doc.commit.slice(0, 7)}</code> ({doc.branch}), Sextant{" "}
        {doc.sextant_version}, scanned {scanTime(doc.scanned_at)}.
      </p>
      {toc.length > 0 && (
        <nav className="toc" aria-label="Contents">
          <p className="toc-h">Contents</p>
          <ol>
            {toc.map((h) => (
              <li key={h.slug}>
                <a href={`#${h.slug}`} onClick={() => land(h.slug)}>
                  {h.text}
                </a>
              </li>
            ))}
          </ol>
        </nav>
      )}
      <article className="md">
        <Markdown text={doc.markdown} />
      </article>
    </main>
  );
}

export default function DocumentPage() {
  return (
    <Suspense>
      <DocumentView />
    </Suspense>
  );
}
