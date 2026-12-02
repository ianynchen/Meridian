"""The checks on the claims of a research session (docs/components/research.md §4.5).

A component with no knowledge of the run around it: claims in, problems out.
"""

from collections.abc import Mapping, Sequence

#: The statuses a research session can write; Meridian alone sets the others.
RUN_STATUSES = ("verified", "cited", "nothing-found")
NOTHING_FOUND = "nothing-found"
#: The start of a cite that code attached to a text (`sources.evidence_in`): a claim holds none.
_MARKER = "[evidence:"
#: The typographic quotes of a web page, as a model types them.
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})


def _words(text: object) -> str:
    return " ".join(str(text or "").translate(_QUOTES).lower().split())


def _page(url: str) -> str:
    """`url` with no anchor and no last slash: one page has one text."""
    return url.split("#", 1)[0].rstrip("/")


def _evidence(claim: Mapping[str, object]) -> list[str]:
    value = claim.get("evidence") or ()
    cites = [value] if isinstance(value, str) else value
    return [str(c) for c in cites if str(c).strip()] if isinstance(cites, Sequence) else []


def _claim_problem(claim: Mapping[str, object], pages: Mapping[str, str]) -> str | None:
    """Why `claim` has no cite that code can check, or None."""
    status = claim.get("status")
    url, quote = str(claim.get("url") or "").strip(), str(claim.get("quote") or "").strip()
    evidence = _evidence(claim)
    if any(_MARKER in str(value) for value in claim.values()):
        return (
            "holds an [evidence: ...] marker; give each cite in `evidence`, one bare cite for"
            " each entry"
        )
    if status not in RUN_STATUSES:
        return (
            f"has the status '{status}'; a research run writes only "
            + ", ".join(RUN_STATUSES)
            + ". A fact with no source is not a claim: raise a question for it"
        )
    if status == "verified":
        if url or quote:
            return "is verified, so its cite is evidence; give it no url and no quote"
        if not evidence:
            return "has no evidence cite; cite the file that you read, or the recorded decision"
        return None
    if evidence:
        return f"is {status}, so it has no evidence; evidence is the cite of a verified claim"
    if status == NOTHING_FOUND:
        if url or quote:
            return "is nothing-found, which states no fact; give it no cite"
        return None
    if not url or not quote:
        return "is cited, so it needs a url and a quote from that page"
    text = {_page(u): t for u, t in pages.items()}.get(_page(url))
    if text is None:
        return f"did not open {url} in this run; open the page, a search result is not a source"
    if _words(quote) not in _words(text):
        if "..." in quote or "…" in quote:
            return "the quote has an ellipsis; quote one unbroken passage of the page, no ellipsis"
        return f"the page {url} does not hold the quote; quote the words of the page"
    return None


def check_claims(
    claims: Sequence[Mapping[str, object]],
    subjects: Sequence[str],
    pages: Mapping[str, str],
) -> list[str]:
    """The problems of a session's `claims`, each a sentence for its repair turn; empty when
    each claim has a cite that code can check and each of `subjects` has an answer.
    `pages` is the text of each page the run opened, by URL."""
    problems: list[str] = []
    by_subject: dict[str, list[object]] = {subject: [] for subject in subjects}
    for number, claim in enumerate(claims, 1):
        if not isinstance(claim, Mapping):
            problems.append(f"claim {number}: is not a claim; give its fields")
            continue
        subject = str(claim.get("subject") or "")
        if subject not in by_subject:
            problems.append(f"claim {number}: the subject '{subject}' is not one of this run")
            continue
        by_subject[subject].append(claim.get("status"))
        problem = _claim_problem(claim, pages)
        if problem is not None:
            problems.append(f"claim {number}: {problem}")
    for subject, statuses in by_subject.items():
        if not statuses:
            problems.append(
                f"the subject '{subject}' has no claim; when you found nothing, write one"
                f" {NOTHING_FOUND} claim that says what you looked for"
            )
        elif NOTHING_FOUND in statuses and len(statuses) > 1:
            problems.append(
                f"the subject '{subject}' has more than its one {NOTHING_FOUND} claim; keep"
                f" one {NOTHING_FOUND} claim, and only when the subject has no fact"
            )
    return problems


#: The fields of a claim that a session writes, in the order of the declaration.
_FIELDS = ("claim", "status", "evidence", "url", "quote", "inference", "use")


def join(
    by_subject: Mapping[str, Sequence[Mapping[str, object]]], subjects: Sequence[str]
) -> list[dict[str, object]]:
    """The checked claims of each session as the items of the Research section: in the order
    of `subjects`, each with its subject, with no empty field, an exact duplicate of a claim
    of the same subject dropped (so each subject keeps its claims).
    It does no research: two claims that say one fact in other words both stay."""
    joined: list[dict[str, object]] = []
    for subject in subjects:
        seen: list[dict[str, object]] = []  # a copy is dropped inside one subject only
        for claim in by_subject.get(subject, ()):
            fields: dict[str, object] = {}
            for name in _FIELDS:
                value: object = _evidence(claim) if name == "evidence" else claim.get(name)
                if isinstance(value, str):
                    value = value.strip()
                if value:
                    fields[name] = value
            if fields in seen:
                continue
            seen.append(fields)
            joined.append({"subject": subject, **fields})
    return joined
