# Component: decision domains (design, 2026-12-21)

Plan: `docs/superpowers/plans/2026-12-21-domains.md` (MERIDIAN-220).

## 1. What a domain is

A domain is a name and a definition in Binnacle's domain registry. Each decision that
Meridian records has one domain. The name is permanent. Its form is `^[a-z][a-z0-9-]{0,39}$`.
A person can change the definition (`PUT /domains/{name}`). `DomainsService` (`application/domains/service.py`) is the only writer for a person's acts in
the portal: the add at approval and the change of a definition, and only with a human `Actor`.
Two other places add a domain: `ingestion/run.py` adds the domain of each ingested decision
file, and `meridian serve` (`adapters/cli/serve.py`) adds the default domain `architecture` at
start-up.

## 2. What the decisions run does

The prompt shows each active domain with its definition. The model writes these labels for
each decision:

- `DOMAIN`: one registered domain name. The check refuses a name that is not registered.
- `NEW DOMAIN`, `DEFINITION`, `WHY NEW`: a proposal, only when no registered domain fits.
  The three lines go together: the check refuses one or two of them. It refuses a new name
  that is an ACTIVE registered domain already (any case; a name that is registered but not
  active passes the check and is refused later, at approval, with 409), and a name that does not match the form above.

A refused record goes back to the model as a problem to fix. When the proposal is correct, the
run still writes the nearest registered domain in `DOMAIN`.

## 3. Proposals

A proposal has the state `open`, then `approved` or `replaced`. Only a person moves it:

- `approved`: the person approves the name and a definition. `DomainsService` refuses a
  name that exists in the registry (Binnacle's `add_domain` is an upsert, so it asks first),
  then calls `add_domain`.
- `replaced`: the person uses an existing active domain instead.

A proposal that is not `open` cannot be settled again (409). Two decisions that propose the
same name join one open proposal.

## 4. Order of writes, Promote and Decline

The sweep stores the proposal before it records the decision in Binnacle. A stop in
between loses nothing: the next run adds the decision again. The decision is recorded in the
nearest registered domain.

While its proposal is `open`, promotion and Decline of the decision are refused (409: "Approve
the domain ... first, in Decisions, Domains."). Promotion always makes one `promote_refined`
call (`Promoter`, `application/decisions/promotion.py`) with the domain that the person chose
in the form; the form starts from the settled domain (see `docs/components/promotion-flow.md`).

Runs read the promoted decisions of all domains, not one domain, selected by the subjects and
the kind of work of the run (`decisions-pages.md`, "What a run reads"), and the provisional decisions of all domains.

## 5. Routes

- `GET /domains`: the domains (name, definition, active, decision count) and the open proposals.
  An open proposal names no discarded decision, and the list (and its count) leaves it out when all
  its decisions are discarded (MERIDIAN-238). Example: the pass proposes the domain `privacy` for
  one decision, and you discard that decision; the proposal is not shown.
- `POST /domains/proposals/{proposal_id}/approve`: body `name`, `definition`.
- `POST /domains/proposals/{proposal_id}/use-existing`: body `domain`.
- `PUT /domains/{name}`: body `definition`.

Each write returns the same body as `GET /domains`. A proposal that is not open or a name that
exists: 409. A bad name or an empty definition: 422. `use-existing` with a domain that is not
registered or not active: 422. An unknown proposal id: 404. `PUT /domains/{name}` with a name
that is not registered: 404. The page is `/decisions/domains`.

## 6. Not built

- Adding a domain by hand, with no proposal.
- Deactivating a domain. A domain that is deactivated in Binnacle's own CLI makes a Promote
  into it fail with Binnacle's error.
