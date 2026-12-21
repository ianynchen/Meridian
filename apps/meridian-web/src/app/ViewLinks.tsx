import Link from "next/link";

export type ViewLink = { view: string; name: string; href: string };

/** The line of view links of a part of the portal. A link shows its count when `counts`
 * has one for its view. */
export function ViewLinks({
  links,
  current,
  counts,
}: {
  links: readonly ViewLink[];
  current: string;
  counts: Readonly<Record<string, number>> | null;
}) {
  return (
    <ul className="views">
      {links.map((l) => (
        <li key={l.view}>
          <Link
            href={l.href}
            aria-current={l.view === current ? "page" : undefined}
          >
            {l.name}
            {counts && counts[l.view] !== undefined && (
              <>
                {" "}
                <span className="count">{counts[l.view]}</span>
              </>
            )}
          </Link>
        </li>
      ))}
    </ul>
  );
}
