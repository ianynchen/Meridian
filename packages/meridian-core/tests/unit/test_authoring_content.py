"""`authoring.content`: the content rules need only the declaration (MERIDIAN-212)."""

import ast
from pathlib import Path
from uuid import uuid4

from meridian.application.authoring.content import checks, new_revision
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator
from meridian.domain.authoring import build_first_draft


def test_the_content_rules_need_only_a_declaration() -> None:
    content, _ = build_first_draft(
        load_declaration(), "prd", "ACME",
        {"narrative": {}, "structured": {}, "review_items": []}, "agent:x",
    )  # fmt: skip
    document_id = uuid4()

    findings = checks(load_declaration(), content.as_document_content(), {})
    revision = new_revision(
        load_declaration(), uuid4(), document_id, "prd", None, content, operator()
    )

    assert isinstance(findings, list)
    assert revision.document_id == document_id


def test_content_does_not_import_the_service() -> None:
    source = Path(__file__).parents[2] / "src/meridian/application/authoring/content.py"
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source.read_text())):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{alias.name}" for alias in node.names} | {
                node.module or ""
            }
    # a relative import (`from .service import x`) has the module "service"
    assert not {n for n in imported if "service" in n.split(".")}
