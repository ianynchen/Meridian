"use client";

import { useEffect, useId, useRef, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { headings } from "../../lib/markdownToc";

/** The part of a hast node this file reads. */
type Node = {
  type: string;
  tagName?: string;
  value?: string;
  depth?: number;
  properties?: Record<string, unknown>;
  children?: Node[];
};

/** Leaves out the document's own `# <name>` line when it is the first block: the page
 * head carries the name (ruling R15). */
const dropTitle = () => (tree: Node) => {
  const first = tree.children?.[0];
  if (first?.type === "heading" && first.depth === 1) tree.children?.shift();
};

/** Gives the `h2` and `h3` elements the contents list's slugs, in order, so each contents
 * link finds its heading. */
function headingIds(text: string) {
  return () => (tree: Node) => {
    const slugs = headings(text).map((h) => h.slug);
    let i = 0;
    const walk = (node: Node) => {
      if ((node.tagName === "h2" || node.tagName === "h3") && i < slugs.length)
        node.properties = { ...node.properties, id: slugs[i++] };
      node.children?.forEach(walk);
    };
    walk(tree);
  };
}

/** Mermaid's `base` theme in the house colours (spec "A document"): white boxes,
 * `line-strong` borders, `ink` text. Mermaid's own colours are not used: a colour in
 * Meridian always has a meaning. */
const THEME = {
  fontSize: "14px",
  primaryColor: "#ffffff",
  primaryBorderColor: "#b6bcc6",
  primaryTextColor: "#1d2431",
  actorBkg: "#ffffff",
  actorBorder: "#b6bcc6",
  actorTextColor: "#1d2431",
  actorLineColor: "#b6bcc6",
  signalColor: "#1d2431",
  signalTextColor: "#1d2431",
  labelBoxBkgColor: "#eef1f5",
  labelBoxBorderColor: "#b6bcc6",
  noteBkgColor: "#eef1f5",
  noteBorderColor: "#b6bcc6",
  lineColor: "#5a6272",
};

/** A `mermaid` code block: drawn when it comes into view, so a long document opens fast.
 * Until then, and when Mermaid cannot draw it, it stays as code. */
function MermaidBlock({ code }: { code: string }) {
  const box = useRef<HTMLDivElement>(null);
  const id = `mmd-${useId().replace(/[^A-Za-z0-9_-]/g, "")}`;
  const [svg, setSvg] = useState<string | null>(null);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let live = true;
    const seen = new IntersectionObserver(
      async ([entry]) => {
        if (!entry.isIntersecting) return;
        seen.disconnect();
        try {
          const { default: mermaid } = await import("mermaid");
          mermaid.initialize({
            startOnLoad: false,
            securityLevel: "strict",
            suppressErrorRendering: true,
            theme: "base",
            themeVariables: {
              ...THEME,
              fontFamily: getComputedStyle(document.body).fontFamily,
            },
            sequence: {
              wrap: true,
              width: 150,
              actorMargin: 24,
              mirrorActors: false,
              useMaxWidth: true,
            },
          });
          const drawn = await mermaid.render(id, code);
          if (live) setSvg(drawn.svg);
        } catch {
          // a parse or render failure: the block stays as code
        }
      },
      { rootMargin: "200px" },
    );
    seen.observe(el);
    return () => {
      live = false;
      seen.disconnect();
    };
  }, [id, code]);
  return svg === null ? (
    <div ref={box}>
      <pre>
        <code className="language-mermaid">{code}</code>
      </pre>
    </div>
  ) : (
    <div
      className="diagram"
      // biome-ignore lint/security/noDangerouslySetInnerHtml: Mermaid's strict mode sanitizes the SVG, and its labels are escaped
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}

const components: Components = {
  // the page's name is its one h1; a later # heading is a part of the document
  h1: "h2",
  pre({ node, children }) {
    const code = (node as Node | undefined)?.children?.[0];
    const lang = code?.properties?.className;
    if (
      code?.tagName === "code" &&
      Array.isArray(lang) &&
      lang.includes("language-mermaid")
    ) {
      const text = (code.children ?? []).map((c) => c.value ?? "").join("");
      return <MermaidBlock code={text} />;
    }
    return <pre>{children}</pre>;
  },
};

/** A scanned document's Markdown (spec "A document"): GFM, raw HTML shown as text (no
 * `rehype-raw`), and each `mermaid` block drawn as a diagram. */
export function Markdown({ text }: { text: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm, dropTitle]}
      rehypePlugins={[headingIds(text)]}
      components={components}
    >
      {text}
    </ReactMarkdown>
  );
}
