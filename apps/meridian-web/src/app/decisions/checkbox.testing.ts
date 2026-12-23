import { isValidElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";

type Box = {
  checked: boolean;
  disabled?: boolean;
  onChange: (e: { target: { checked: boolean } }) => void;
};

/** The checkbox of a form whose label starts with `label`, for a test to read and to press:
 * the tests have no DOM. It throws when there is none. */
export function checkbox(tree: ReactNode, label: string) {
  const find = (node: ReactNode): Box | undefined => {
    if (Array.isArray(node)) {
      for (const n of node) {
        const hit = find(n);
        if (hit) return hit;
      }
      return undefined;
    }
    if (!isValidElement<{ children?: ReactNode }>(node)) return undefined;
    if (typeof node.type === "function")
      return find((node.type as (p: unknown) => ReactNode)(node.props));
    const kids = node.props.children;
    if (
      node.type === "label" &&
      renderToStaticMarkup(node)
        .replace(/<[^>]*>/g, "")
        .trim()
        .startsWith(label)
    )
      return [kids]
        .flat()
        .filter((k) => isValidElement<Box>(k))
        .find((k) => k.type === "input")?.props;
    return find(kids);
  };
  const box = find(tree);
  if (!box) throw new Error(`no checkbox "${label}"`);
  return {
    checked: box.checked,
    disabled: box.disabled === true,
    press: () => box.onChange({ target: { checked: !box.checked } }),
  };
}
