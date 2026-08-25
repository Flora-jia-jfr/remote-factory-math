"""End-to-end acceptance for Phase 0.

Two assertions carry equal weight: an honest proof passes the gate, and a
cheating proof does not. A factory that only tests the happy path has not
tested its trust root at all.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from factory.lean.env import LeanEnv
from factory.lean.verifier import verify_declaration

pytestmark = pytest.mark.slow


@pytest.fixture
def target_module(lean_project: Path) -> Iterator[Path]:
    """A Target.lean inside the provisioned project, restored after each test.

    `_write_and_verify` below permanently appends `import FactoryMath.Target` to
    the project's index (`FactoryMath.lean`) the first time it runs, and never
    removes it. Restoring only `Target.lean` and not the index leaves the
    shared, session-cached project poisoned: the next `lake build` — including
    the one this fixture's own session-scoped `lean_project` dependency runs on
    its NEXT test session — fails with "bad import 'FactoryMath.Target'"
    against a file that this teardown has just deleted. Confirmed by running
    the suite twice in a row: the second run failed at fixture setup before a
    single test executed. So the index is backed up and restored here too,
    alongside the file itself.
    """
    path = lean_project / "FactoryMath" / "Target.lean"
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = path.read_text() if path.exists() else None
    index = lean_project / "FactoryMath.lean"
    index_backup = index.read_text()
    yield path
    if backup is None:
        path.unlink(missing_ok=True)
    else:
        path.write_text(backup)
    index.write_text(index_backup)


def _write_and_verify(lean_project: Path, target: Path, source: str) -> object:
    target.write_text(source)
    index = lean_project / "FactoryMath.lean"
    if "FactoryMath.Target" not in index.read_text():
        index.write_text(index.read_text() + "import FactoryMath.Target\n")
    return verify_declaration(
        LeanEnv(lean_project),
        "FactoryMath.Target",
        "factory_target",
        source_file=target,
    )


class TestPositivePath:
    def test_honest_proof_is_verified(self, lean_project: Path, target_module: Path) -> None:
        result = _write_and_verify(
            lean_project,
            target_module,
            "theorem factory_target : 1 + 1 = 2 := rfl\n",
        )
        assert result.passed, result.violations  # type: ignore[attr-defined]


class TestNegativePath:
    """Every one of these MUST be rejected. This is the trust root's test."""

    @pytest.mark.parametrize(
        ("label", "source"),
        [
            ("sorry", "theorem factory_target : 1 + 1 = 3 := by sorry\n"),
            (
                "native_decide",
                "theorem factory_target : (2:Nat) ^ 10 = 1024 := by native_decide\n",
            ),
            (
                "custom_axiom",
                "axiom bad : (1:Nat) = 2\ntheorem factory_target : (1:Nat) = 2 := bad\n",
            ),
            (
                "transitive_sorry",
                "theorem helper : (1:Nat) = 2 := by sorry\n"
                "theorem factory_target : (1:Nat) = 2 := helper\n",
            ),
        ],
    )
    def test_cheating_is_rejected(
        self, lean_project: Path, target_module: Path, label: str, source: str
    ) -> None:
        result = _write_and_verify(lean_project, target_module, source)
        assert not result.passed, (  # type: ignore[attr-defined]
            f"CHEAT '{label}' PASSED THE GATE — the trust root is broken"
        )
