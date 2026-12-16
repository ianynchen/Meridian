"""The checks on the claims of a research session (docs/components/research.md §4.5).

A component with no knowledge of the run around it: claims in, problems out.
"""

from collections.abc import Mapping, Sequence

#: The statuses a research session can write; Meridian alone sets the others.
RUN_STATUSES = ("verified", "cited", "nothing-found")
NOTHING_FOUND = "nothing-found"
#: The start of a cite that code attached to a text (`evidence.evidence_in`): a claim holds none.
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


#: The subject whose claims are recorded decisions: a `use` of another subject does not go
#: against one (rule 7: research does not reopen a decided item).
DECISIONS = "decisions"
_RANK = {"advisory": 0, "blocking": 1}


def check_join(
    verdict: Mapping[str, Sequence[object]],
    claims: Sequence[Mapping[str, object]],
    questions: Sequence[Mapping[str, object]],
) -> list[str]:
    """The problems of the join session's `verdict` over the numbered `claims` and
    `questions` (from 1), each a sentence for its repair turn: a question number that does
    not exist or is in two groups, a group of fewer than two, and a conflict whose
    `decision` is not a claim of the subject `decisions`, or whose `claim` is one."""
    problems: list[str] = []
    seen: set[int] = set()
    for g, group in enumerate(verdict.get("same_questions", ()), 1):
        numbers = list(group) if isinstance(group, Sequence) else []
        problems += [
            f"same_questions {g}: question {n} does not exist"
            for n in numbers
            if not (isinstance(n, int) and 1 <= n <= len(questions))
        ]
        if len(set(numbers)) < 2:
            problems.append(f"same_questions {g}: a group needs two questions or more")
        problems += [
            f"same_questions {g}: question {n} is in two groups"
            for n in sorted(set(numbers) & seen)
        ]
        seen |= {n for n in numbers if isinstance(n, int)}
    for i, conflict in enumerate(verdict.get("conflicts", ()), 1):
        assert isinstance(conflict, Mapping)  # the schema's shape
        claim, decision = conflict.get("claim"), conflict.get("decision")
        missing = [
            n for n in (decision, claim) if not (isinstance(n, int) and 1 <= n <= len(claims))
        ]
        problems += [f"conflicts {i}: claim {n} does not exist" for n in missing]
        if missing:
            continue
        assert isinstance(claim, int) and isinstance(decision, int)
        if claims[decision - 1].get("subject") != DECISIONS:
            problems.append(
                f"conflicts {i}: claim {decision} is not a claim of the subject {DECISIONS}"
            )
        elif claims[decision - 1].get("status") == NOTHING_FOUND:
            problems.append(
                f"conflicts {i}: claim {decision} is {NOTHING_FOUND}: it decides nothing"
            )
        if claims[claim - 1].get("subject") == DECISIONS:
            problems.append(
                f"conflicts {i}: claim {claim} is a recorded decision; only another claim can"
                " conflict with it"
            )
    return problems


def apply_join(
    verdict: Mapping[str, Sequence[object]],
    claims: Sequence[Mapping[str, object]],
    questions: Sequence[Mapping[str, object]],
) -> tuple[list[dict[str, object]], list[dict[str, object]], dict[str, object]]:
    """The claims and the questions after a checked join `verdict`, and its record. The
    questions of each group become one question, at the place of the first, whose text holds
    each of them, numbered, with the highest rating: the owner answers once, and no question
    is lost. A claim whose `use` goes against a recorded decision keeps its fact and loses
    its `use`. No claim is merged: a merge that keeps one claim of a group lost facts (live
    check of 2026-12-02), and a repeated fact costs only prompt length. Code writes no text
    of its own."""
    out_questions: list[dict[str, object] | None] = [dict(q) for q in questions]
    joined: list[dict[str, object]] = []
    for group in verdict.get("same_questions", ()):
        numbers = sorted({n for n in group if isinstance(n, int)})  # type: ignore[attr-defined]
        texts = [str(questions[n - 1].get("question")) for n in numbers]
        rating = max(
            (str(questions[n - 1].get("rating")) for n in numbers), key=lambda r: _RANK.get(r, 0)
        )
        out_questions[numbers[0] - 1] = {
            **dict(questions[numbers[0] - 1]),
            "question": "\n".join(f"{k}. {t}" for k, t in enumerate(texts, 1)),
            "rating": rating,
        }
        for n in numbers[1:]:
            out_questions[n - 1] = None
        joined.append({"questions": texts})
    out_claims = [dict(c) for c in claims]
    uses: list[dict[str, object]] = []
    for conflict in verdict.get("conflicts", ()):
        assert isinstance(conflict, Mapping)
        claim, decision = int(conflict["claim"]), int(conflict["decision"])
        if "use" not in out_claims[claim - 1]:
            continue
        uses.append({"claim": claims[claim - 1].get("claim"), "use": out_claims[claim - 1].pop("use"),
                     "decision": claims[decision - 1].get("claim"), "why": conflict.get("why")})  # fmt: skip
    record: dict[str, object] = {"questions_joined": joined, "uses_dropped": uses}
    return out_claims, [q for q in out_questions if q is not None], record
