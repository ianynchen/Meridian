import Link from "next/link";
import type { components } from "@/lib/generated/api";

type Brief = components["schemas"]["OwnerBriefOut"];
type Statement = components["schemas"]["BriefStatementOut"];
type Cite = components["schemas"]["CiteOut"];

type Where = {
  documentId: string;
  sections: { id: string; title: string }[];
  // Open the section of a block of this document, then scroll to it (no block: the section).
  onShow: (sectionId: string, blockId: string | null) => void;
};

/** A link to a cited block: on this page it opens the block's section; a block of an
 * ancestor opens that document's page at the block. A cited section heading (no block) links
 * to the section. */
function CiteLink({
  cite,
  children,
  where,
}: {
  cite: Cite;
  children: React.ReactNode;
  where: Where;
}) {
  const anchor = cite.block_id
    ? `block-${cite.block_id}`
    : `section-${cite.section_id}`;
  if (cite.document_id !== where.documentId)
    return (
      <Link href={`/documents/${cite.document_id}#${anchor}`}>{children}</Link>
    );
  return (
    <a
      href={`#${anchor}`}
      onClick={(e) => {
        e.preventDefault();
        where.onShow(cite.section_id, cite.block_id ?? null);
      }}
    >
      {children}
    </a>
  );
}

function Cites({ cites, where }: { cites: Cite[]; where: Where }) {
  return (
    <>
      {cites.map((c) => (
        <span key={`${c.document_id}-${c.section_id}-${c.block_id}`}>
          {" "}
          [
          <CiteLink cite={c} where={where}>
            {where.sections.find(
              (s) =>
                s.id === c.section_id && c.document_id === where.documentId,
            )?.title ?? `${c.section_id}, other document`}
          </CiteLink>
          ]
        </span>
      ))}
    </>
  );
}

function Statements({
  items,
  where,
  ordered = false,
}: {
  items: Statement[];
  where: Where;
  ordered?: boolean;
}) {
  if (items.length === 0) return <p>None.</p>;
  const rows = items.map((s, i) => (
    // biome-ignore lint/suspicious/noArrayIndexKey: a brief never changes order
    <li key={i}>
      {s.text}
      <Cites cites={s.cites} where={where} />
    </li>
  ));
  return ordered ? <ol>{rows}</ol> : <ul>{rows}</ul>;
}

/** The owner brief of a reviewed revision (owner-brief §3.5), in its five parts, open; and
 * `notes`: that it is from an older revision, or that a new one is being written. */
export function OwnerBrief({
  brief,
  notes,
  ...where
}: Where & { brief: Brief | null; notes: string[] }) {
  return (
    <section>
      <h2>Owner brief</h2>
      {notes.map((n) => (
        <p key={n} role="status">
          {n}
        </p>
      ))}
      {brief && (
        <>
          <h3>What this is</h3>
          <Statements items={brief.what} where={where} />
          <h3>How it works</h3>
          <Statements items={brief.how} where={where} ordered />
          <h3>The decisions that matter</h3>
          {brief.decisions.length === 0 ? (
            <p>None.</p>
          ) : (
            brief.decisions.map((d) => (
              <div key={d.id}>
                <h4>
                  <CiteLink cite={d.block} where={where}>
                    {d.id}
                  </CiteLink>
                </h4>
                <dl>
                  <dt>Background</dt>
                  <dd>{d.background}</dd>
                  <dt>The choice</dt>
                  <dd>{d.choice}</dd>
                  <dt>What it means for you</dt>
                  <dd>
                    {d.effect}
                    <Cites cites={d.cites} where={where} />
                  </dd>
                </dl>
              </div>
            ))
          )}
          <h3>Risks</h3>
          <Statements items={brief.risks} where={where} />
          <h3>What is not built</h3>
          <Statements items={brief.not_built} where={where} />
        </>
      )}
    </section>
  );
}
