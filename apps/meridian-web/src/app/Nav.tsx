"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Evolve } from "./Evolve";

const PARTS = [
  ["/projects", "Projects"],
  ["/systems", "Systems"],
  ["/decisions", "Decisions"],
  ["/review-quality", "Review quality"],
  ["/settings", "Settings"],
] as const;

/** The site header: the parts of the product, and the button "Evolve". A document belongs to a project, so a
 * document page marks Projects. */
export function Nav() {
  const path = usePathname();
  const here = (href: string) =>
    path.startsWith(href) ||
    (href === "/projects" && path.startsWith("/documents"));
  return (
    <header className="shell">
      <nav aria-label="Main">
        <Link href="/" className="brand">
          Meridian
        </Link>
        {PARTS.map(([href, label]) => (
          <Link
            key={href}
            href={href}
            aria-current={here(href) ? "page" : undefined}
          >
            {label}
          </Link>
        ))}
        <Evolve />
      </nav>
    </header>
  );
}
