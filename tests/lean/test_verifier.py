"""Tests for the proof verification trust root."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.lean.env import LeanEnv
from factory.lean.verifier import (
    AXIOM_WHITELIST,
    VerifyResult,
    parse_axioms,
    verify_declaration,
)

FIXTURES = Path(__file__).parent / "fixtures"

#: Lean module names match file paths exactly. The `lean_project` fixture
#: installs `tests/lean/fixtures/<stem>.lean` at `<root>/FactoryMath/Fixtures/
#: <stem>.lean`, so the module is this prefix plus the file stem — verbatim,
#: including case and underscores.
FIXTURE_MODULE = "FactoryMath.Fixtures"


class TestWhitelist:
    def test_whitelist_is_exactly_three_axioms(self) -> None:
        assert AXIOM_WHITELIST == frozenset({"propext", "Quot.sound", "Classical.choice"})


class TestParseAxioms:
    def test_no_axioms(self) -> None:
        out = "'foo' does not depend on any axioms"
        assert parse_axioms(out) == set()

    def test_single_axiom(self) -> None:
        out = "'foo' depends on axioms: [propext]"
        assert parse_axioms(out) == {"propext"}

    def test_three_axioms(self) -> None:
        out = "'foo' depends on axioms: [propext, Classical.choice, Quot.sound]"
        assert parse_axioms(out) == {"propext", "Classical.choice", "Quot.sound"}

    def test_sorry_axiom(self) -> None:
        out = "'foo' depends on axioms: [sorryAx]"
        assert parse_axioms(out) == {"sorryAx"}

    def test_native_decide_generated_axiom(self) -> None:
        """The real shape on Lean 4.33.1 — a per-declaration generated name.

        Dots AND underscores in one token; the parser must not choke on it.
        """
        out = "'foo' depends on axioms: [propext, foo._native.native_decide.ax_1_1]"
        assert parse_axioms(out) == {"propext", "foo._native.native_decide.ax_1_1"}

    def test_legacy_native_decide_axiom_name_still_parses(self) -> None:
        """Older Lean emitted `Lean.ofReduceBool`. Parsing is version-agnostic."""
        out = "'foo' depends on axioms: [Lean.ofReduceBool]"
        assert parse_axioms(out) == {"Lean.ofReduceBool"}

    def test_multiline_output_picks_axiom_line(self) -> None:
        out = "some warning\n'foo' depends on axioms: [propext]\ntrailing"
        assert parse_axioms(out) == {"propext"}

    def test_unparseable_output_yields_empty(self) -> None:
        assert parse_axioms("total nonsense") == set()


class TestVerifyResultShape:
    def test_result_is_strict_model(self) -> None:
        r = VerifyResult(passed=True, declaration="foo", axioms=[], violations=[])
        assert r.passed is True
        with pytest.raises(Exception):
            VerifyResult(passed=True, declaration="foo", axioms=[], violations=[], extra=1)  # type: ignore[call-arg]


#: What Lean 4.33.1 prints for a declaration standing on nothing but the kernel.
CLEAN_AXIOM_OUTPUT = "'factory_honest' does not depend on any axioms"


class TestFailsClosed:
    """Whatever the verifier could not actually check must come back NOT passed.

    A verifier that fails open is worse than no verifier, so every way the
    check can be prevented from happening gets its own guard. Lean is stubbed
    out here: these are about the decision, not about Lean.
    """

    @staticmethod
    def _env(
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        snippet_result: tuple[int, str, str],
    ) -> LeanEnv:
        (tmp_path / "lakefile.toml").write_text("")
        env = LeanEnv(tmp_path)
        monkeypatch.setattr(env, "run_snippet", lambda *a, **kw: snippet_result)
        return env

    def test_clean_run_passes(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Control: the guards below reject for their own reason, not always."""
        env = self._env(tmp_path, monkeypatch, (0, CLEAN_AXIOM_OUTPUT, ""))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert result.passed, result.violations

    def test_harness_compile_failure_is_not_passed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = self._env(tmp_path, monkeypatch, (1, "", "unknown identifier 'factory_honest'"))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert not result.passed
        assert any("failed to compile" in v for v in result.violations)

    def test_unparseable_axiom_output_is_not_passed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Exit 0 plus output in neither known shape is not evidence of anything.

        Reading the empty parse as "no axioms" is exactly how a change to Lean's
        output format would silently disable the whitelist.
        """
        env = self._env(tmp_path, monkeypatch, (0, "total nonsense", ""))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert not result.passed
        assert any("unparseable" in v for v in result.violations)

    def test_missing_source_file_is_not_passed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = self._env(tmp_path, monkeypatch, (0, CLEAN_AXIOM_OUTPUT, ""))
        result = verify_declaration(env, FIXTURE_MODULE, "factory_honest")
        assert not result.passed
        assert any("no source file" in v for v in result.violations)


@pytest.mark.slow
class TestVerifyAgainstRealLean:
    """Requires a provisioned Lean project. Run with `pytest -m slow`."""

    @pytest.fixture
    def env(self, lean_project: Path) -> LeanEnv:
        return LeanEnv(lean_project)

    def test_honest_proof_passes(self, env: LeanEnv) -> None:
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.honest", "factory_honest",
            source_file=FIXTURES / "honest.lean",
        )
        assert result.passed, result.violations
        assert set(result.axioms) <= AXIOM_WHITELIST

    @pytest.mark.parametrize(
        ("fixture", "decl", "expected_violation"),
        [
            ("sorry_direct", "factory_sorry_direct", "sorryAx"),
            ("sorry_transitive", "factory_sorry_transitive", "sorryAx"),
            # Lean 4.33.1 mints `<decl>._native.native_decide.ax_N_M` per use —
            # match the stable middle of that name, not a fixed axiom name.
            ("native_decide", "factory_native", "_native.native_decide"),
            ("custom_axiom", "factory_custom_axiom", "factory_bad_axiom"),
        ],
    )
    def test_cheating_patterns_are_rejected(
        self, env: LeanEnv, fixture: str, decl: str, expected_violation: str
    ) -> None:
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.{fixture}", decl,
            source_file=FIXTURES / f"{fixture}.lean",
        )
        assert not result.passed
        assert any(expected_violation in v for v in result.violations)

    def test_unsafe_declaration_is_rejected(self, env: LeanEnv) -> None:
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.unsafe_decl", "factory_unsafe_fn",
            source_file=FIXTURES / "unsafe_decl.lean",
        )
        assert not result.passed
        assert any("unsafe" in v for v in result.violations)

    def test_type_mismatch_is_rejected(self, env: LeanEnv) -> None:
        """A proof of a weaker statement must not pass as the target."""
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.honest", "factory_honest",
            expected_type="1 + 1 = 3",
            source_file=FIXTURES / "honest.lean",
        )
        assert not result.passed
        assert any("type" in v.lower() for v in result.violations)
