"use client";

import { useEffect, useState } from "react";
import { flowDiagram } from "@/lib/flowDiagram";

/** One flow of a low-level TDD drawn as a Mermaid sequence diagram (low-level-flows §3.4).
 * Mermaid is a lazy chunk, loaded in the browser only. When it cannot draw the flow, the
 * diagram is left out: the record tables under it carry the same content. */
export function FlowDiagram({
  blockId,
  label,
  fields,
}: {
  blockId: string;
  label: string;
  fields: Record<string, unknown>;
}) {
  const [svg, setSvg] = useState<string | null>(null);
  // the text, not the record, keys the effect: a refresh draws again only when the flow changes
  const text = flowDiagram(fields);
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const { default: mermaid } = await import("mermaid");
        // no error SVG on the page: on a failure the record tables are the only view
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          suppressErrorRendering: true,
          // long step texts wrap inside the diagram; no second row of actors at the bottom
          sequence: { wrap: true, width: 220, mirrorActors: false },
        });
        const id = `flow-${blockId.replace(/[^A-Za-z0-9_-]/g, "")}`;
        const drawn = await mermaid.render(id, text);
        if (live) setSvg(drawn.svg);
      } catch {
        // a parse or render failure: the record tables stay as the only view
        if (live) setSvg(null);
      }
    })();
    return () => {
      live = false;
    };
  }, [blockId, text]);
  if (svg === null) return null;
  const name = typeof fields.name === "string" ? fields.name : "";
  return (
    <div
      role="img"
      aria-label={`${label}, ${name}`}
      // biome-ignore lint/security/noDangerouslySetInnerHtml: Mermaid's strict mode sanitizes the SVG, and its labels are escaped
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}
