"""Documentation can't silently drift from the implementation.

These guards fail if a built-in is added/removed without updating
docs/expression-reference.md, or if an op loses its emitter. Keeping
docs trustworthy is an explicit project requirement.
"""

from pathlib import Path

from expressnode.backend.op_emitters import (
    BACKEND_ONLY_OPS,
    all_emitter_ops,
    frontend_op_universe,
)
from expressnode.frontend.builtins import BUILTIN_FNS, BUILTIN_VARS

DOCS = Path(__file__).resolve().parents[3] / "docs" / "expressnode"
REPO = DOCS.parents[1]
NOTES = REPO / "docs" / "notes" / "expressnode"
REF = DOCS / "expression-reference.md"


def test_every_builtin_function_is_documented():
    doc = REF.read_text()
    missing = sorted(n for n in BUILTIN_FNS if n not in doc)
    assert not missing, (
        f"built-in functions absent from expression-reference.md: {missing}"
    )


def test_every_builtin_variable_is_documented():
    doc = REF.read_text()
    missing = sorted(n for n in BUILTIN_VARS if n not in doc)
    assert not missing, (
        f"built-in variables absent from expression-reference.md: {missing}"
    )


def test_emitter_registry_covers_frontend_universe():
    """Restated here so the M5 suite alone guarantees the core contract:
    every frontend op has an emitter."""
    missing = sorted(frontend_op_universe() - all_emitter_ops())
    assert not missing, f"ops with no emitter: {missing}"


def test_backend_only_ops_are_registered_and_excluded_from_frontend():
    for op in BACKEND_ONLY_OPS:
        assert op in all_emitter_ops()
        assert op not in frontend_op_universe()


def test_key_docs_exist():
    for name in ("grouping.md", "emission.md", "evaluator.md", "osl.md",
                 "glsl.md", "gpu.md", "expression-reference.md",
                 "existing-alternatives.md"):
        assert (DOCS / name).exists(), f"missing docs/{name}"
    for path in (REPO / "expressnode" / "README.md", DOCS / "TESTING.md", REPO / "LICENSE"):
        assert path.exists(), f"missing {path.relative_to(REPO)}"
    # the build history and the original design plans are kept as notes
    for name in ("SPEC.md", "SCOPE.md", "PLAN.md", "TESTING-CHECKLIST.md"):
        assert (NOTES / "design" / name).exists(), f"missing docs/notes/expressnode/design/{name}"
    assert (NOTES / "HISTORY.md").exists()
