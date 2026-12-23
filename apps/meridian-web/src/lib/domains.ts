/** The Domains view's words (MERIDIAN-220): small checks on what `GET /domains` gave. */
import type { components } from "./generated/api";

export type Domains = components["schemas"]["DomainsOut"];
export type Domain = components["schemas"]["DomainOut"];

/** A domain name is permanent; this is its form (the API checks it again). */
const NAME = /^[a-z][a-z0-9-]{0,39}$/;

/** The count on the view link: the open proposals (the API lists open ones only, oldest
 * first, so the page keeps its order). */
export const proposalCount = (d: Domains): number => d.proposals.length;

export const canApprove = (name: string, definition: string): boolean =>
  NAME.test(name) && definition.trim() !== "";

/** The domains that "Use an existing domain" may name. */
export const activeDomains = (d: Domains): Domain[] =>
  d.domains.filter((x) => x.active);

/** The domain that a form starts with: the decision's own when it is active, else the first
 * active one. */
export const startDomain = (own: string, active: Domain[]): string =>
  active.some((d) => d.name === own) ? own : (active[0]?.name ?? "");
