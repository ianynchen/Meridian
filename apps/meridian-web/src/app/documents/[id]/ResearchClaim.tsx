import type { BlockOut } from "@/lib/blockText";
import { evidenceHref, STATUS_WORDS, webHref } from "../../../lib/research";

function Linked({ text, href }: { text: string; href: string | null }) {
  return href ? (
    <a href={href} target="_blank" rel="noreferrer">
      {text}
    </a>
  ) : (
    text
  );
}

/** How the page shows the fields of a research claim: the status in words, the web page
 * and each cite as a link when it has an address (research.md §7). */
export function claimShown(
  fields: BlockOut["fields"],
): Record<string, [string, React.ReactNode]> {
  const status = String(fields?.status ?? "");
  const url = fields?.url;
  const cites = [fields?.evidence ?? []].flat().map(String);
  return {
    status: ["Status", STATUS_WORDS[status] ?? status],
    url: [
      "Web page",
      typeof url === "string" ? (
        <Linked key="url" text={url} href={webHref(url)} />
      ) : (
        String(url ?? "")
      ),
    ],
    evidence: [
      "Code or decision",
      cites.map((cite, n) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the cites in their stored order
        <div key={n}>
          <Linked text={cite} href={evidenceHref(cite)} />
        </div>
      )),
    ],
  };
}
