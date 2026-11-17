"""The generators name no document type, no section and no shape (spec §4).

The strings `prd`, `frd` and every section and shape id may appear only in
`v1.yaml` and in tests. If a generator hardcoded one, adding a document type
to the declaration would no longer be enough — which is the defect FR-1.16
exists to remove. Docstrings are string constants too; the comparison is
whole-string, so prose is unaffected.
"""

import ast
from pathlib import Path

from meridian.application.docmodel import load_declaration

REPO_ROOT = Path(__file__).parents[4]
GENERATORS = REPO_ROOT / "packages/meridian-core/src/meridian/application/docmodel"


def test_generators_name_no_document_type_or_section() -> None:
    declaration = load_declaration()
    names = (
        {t.id for t in declaration.document_types}
        | {s.id for t in declaration.document_types for s in t.sections}
        | {s.id for s in declaration.criterion_shapes}
    )
    # instructions.py names a lane target "tdd" for the frozen v4 to v6, where it is not
    # a declared type (DEC-0013); from v7 on it is declared and the fallback is unused.
    allowed = {("instructions.py", "tdd")}
    checked = 0
    for path in sorted(GENERATORS.glob("*.py")):
        checked += 1
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value not in names or (path.name, node.value) in allowed, (
                    f"{path.name} names {node.value!r}"
                )
    assert checked >= 6  # the audit found the modules it exists to read
