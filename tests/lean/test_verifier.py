"""Tests for the proof verification trust root."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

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
        with pytest.raises(ValidationError):
            VerifyResult(passed=True, declaration="foo", axioms=[], violations=[], extra=1)  # type: ignore[call-arg]

    def test_type_is_unchecked_by_default(self) -> None:
        """A result must never imply a statement check that did not happen."""
        r = VerifyResult(passed=True, declaration="foo", axioms=[], violations=[])
        assert r.checked_type is False


#: What Lean 4.33.1 prints for a declaration standing on nothing but the kernel.
CLEAN_AXIOM_OUTPUT = "'factory_honest' does not depend on any axioms"


def _stub_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    snippet_result: tuple[int, str, str],
    *,
    build_result: tuple[int, str, str] = (0, "", ""),
) -> LeanEnv:
    """A LeanEnv with both Lean entry points stubbed. No toolchain required."""
    (tmp_path / "lakefile.toml").write_text("")
    env = LeanEnv(tmp_path)
    monkeypatch.setattr(env, "run_snippet", lambda *a, **kw: snippet_result)
    monkeypatch.setattr("factory.lean.verifier._lake_build", lambda *a, **kw: build_result)
    return env


class TestFailsClosed:
    """Whatever the verifier could not actually check must come back NOT passed.

    A verifier that fails open is worse than no verifier, so every way the
    check can be prevented from happening gets its own guard. Lean is stubbed
    out here: these are about the decision, not about Lean.
    """

    def test_clean_run_passes(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Control: the guards below reject for their own reason, not always."""
        env = _stub_env(tmp_path, monkeypatch, (0, CLEAN_AXIOM_OUTPUT, ""))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert result.passed, result.violations

    def test_harness_compile_failure_is_not_passed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _stub_env(tmp_path, monkeypatch, (1, "", "unknown identifier 'factory_honest'"))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert not result.passed
        assert any("failed to compile" in v for v in result.violations)

    def test_compile_failure_reports_the_stdout_message(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`lake env lean` logs to stdout, so quoting stderr renders empty.

        An empty reason makes "the proof is wrong", "the module was never
        built" and "lake is missing" indistinguishable.
        """
        env = _stub_env(tmp_path, monkeypatch, (1, "boom.lean:1:0: error: real reason", ""))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert not result.passed
        assert any("real reason" in v for v in result.violations), result.violations

    def test_failed_build_is_not_passed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _stub_env(
            tmp_path,
            monkeypatch,
            (0, CLEAN_AXIOM_OUTPUT, ""),
            build_result=(1, "error: build failed", ""),
        )
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert not result.passed
        assert any("lake build" in v for v in result.violations), result.violations

    def test_unparseable_axiom_output_is_not_passed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Exit 0 plus output in neither known shape is not evidence of anything.

        Reading the empty parse as "no axioms" is exactly how a change to Lean's
        output format would silently disable the whitelist.
        """
        env = _stub_env(tmp_path, monkeypatch, (0, "total nonsense", ""))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert not result.passed
        assert any("no '#print axioms' report" in v for v in result.violations)

    def test_missing_source_file_is_not_passed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _stub_env(tmp_path, monkeypatch, (0, CLEAN_AXIOM_OUTPUT, ""))
        result = verify_declaration(env, FIXTURE_MODULE, "factory_honest")
        assert not result.passed
        assert any("no source file" in v for v in result.violations)

    def test_unsafe_probe_failure_is_not_passed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A declaration safe code cannot name is rejected even with no axioms.

        `unsafe` declarations depend on no axioms at all, so the whitelist
        cannot see them.
        """
        env = _stub_env(tmp_path, monkeypatch, (1, "(kernel) it uses unsafe declaration", ""))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert not result.passed


class TestHarnessInjection:
    """Regression for the crafted-`decl` hole.

    `decl` is pasted into a Lean source file. A newline in it appends further
    commands to the harness, and a second `#print axioms` on a clean
    declaration used to answer for the one under test.
    """

    @staticmethod
    def _recording_env(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, calls: list[object]
    ) -> LeanEnv:
        (tmp_path / "lakefile.toml").write_text("")
        env = LeanEnv(tmp_path)

        def _snippet(*a: object, **kw: object) -> tuple[int, str, str]:
            calls.append(a)
            return (0, CLEAN_AXIOM_OUTPUT, "")

        def _build(*a: object, **kw: object) -> tuple[int, str, str]:
            calls.append(a)
            return (0, "", "")

        monkeypatch.setattr(env, "run_snippet", _snippet)
        monkeypatch.setattr("factory.lean.verifier._lake_build", _build)
        return env

    def test_injected_decl_is_rejected_before_reaching_lean(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[object] = []
        env = self._recording_env(tmp_path, monkeypatch, calls)
        result = verify_declaration(
            env,
            FIXTURE_MODULE,
            "factory_honest\n#print axioms True.intro",
            source_file=FIXTURES / "honest.lean",
        )
        assert not result.passed
        assert any("invalid Lean declaration name" in v for v in result.violations)
        assert calls == [], "a rejected name must never reach a Lean harness"

    def test_injected_module_is_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[object] = []
        env = self._recording_env(tmp_path, monkeypatch, calls)
        result = verify_declaration(
            env, "FactoryMath.Fixtures.honest\nopen Classical", "factory_honest"
        )
        assert not result.passed
        assert any("invalid Lean module name" in v for v in result.violations)
        assert calls == []

    def test_multiline_expected_type_is_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[object] = []
        env = self._recording_env(tmp_path, monkeypatch, calls)
        result = verify_declaration(
            env,
            FIXTURE_MODULE,
            "factory_honest",
            expected_type="True\nexample : False := sorry",
            source_file=FIXTURES / "honest.lean",
        )
        assert not result.passed
        assert calls == []

    @pytest.mark.parametrize(
        "name", ["", " ", "foo bar", "foo;bar", "foo\tbar", "foo\nbar", ".foo", "foo#"]
    )
    def test_unsafe_names_are_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        calls: list[object] = []
        env = self._recording_env(tmp_path, monkeypatch, calls)
        result = verify_declaration(env, FIXTURE_MODULE, name)
        assert not result.passed
        assert calls == []

    @pytest.mark.parametrize(
        "name", ["factory_honest", "Nat.add_comm", "foo'", "Set.image₂", "decide!", "h?"]
    )
    def test_legitimate_lean_names_are_allowed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        """Mathlib names carry primes, dots, subscripts, `!` and `?`."""
        env = _stub_env(tmp_path, monkeypatch, (0, f"'{name}' does not depend on any axioms", ""))
        result = verify_declaration(env, FIXTURE_MODULE, name, source_file=FIXTURES / "honest.lean")
        assert result.passed, result.violations


class TestAxiomReportScoping:
    """The report parsed must be the one naming the declaration under test."""

    def test_second_report_cannot_whitewash_the_first(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Real Lean output shape when two `#print axioms` commands ran.

        Scanning all of stdout and letting "does not depend on any axioms" win
        turned a `sorry` proof into a PASS.
        """
        stdout = (
            "'factory_honest' depends on axioms: [sorryAx]\n"
            "'True.intro' does not depend on any axioms"
        )
        env = _stub_env(tmp_path, monkeypatch, (0, stdout, ""))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert not result.passed
        assert any("sorryAx" in v for v in result.violations), result.violations

    def test_report_for_a_different_declaration_is_not_accepted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        other = "'someone_else' does not depend on any axioms"
        env = _stub_env(tmp_path, monkeypatch, (0, other, ""))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert not result.passed
        assert any("no '#print axioms' report" in v for v in result.violations)

    def test_wrapped_axiom_list_is_parsed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Lean 4.33.1 wraps long axiom lists across lines — measured.

        A line-scoped parser would find no closing bracket and reject a
        legitimate multi-axiom proof.
        """
        stdout = (
            "'factory_honest' depends on axioms: [propext,\n"
            " Quot.sound,\n"
            " Classical.choice]"
        )
        env = _stub_env(tmp_path, monkeypatch, (0, stdout, ""))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert result.passed, result.violations
        assert set(result.axioms) == {"propext", "Quot.sound", "Classical.choice"}


class TestCheckedTypeIsReported:
    """Omitting `expected_type` is allowed, but it must never be silent."""

    def test_absent_expected_type_reports_unchecked(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _stub_env(tmp_path, monkeypatch, (0, CLEAN_AXIOM_OUTPUT, ""))
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert result.passed
        assert result.checked_type is False

    def test_present_expected_type_reports_checked(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _stub_env(tmp_path, monkeypatch, (0, CLEAN_AXIOM_OUTPUT, ""))
        result = verify_declaration(
            env,
            FIXTURE_MODULE,
            "factory_honest",
            expected_type="1 + 1 = 2",
            source_file=FIXTURES / "honest.lean",
        )
        assert result.passed
        assert result.checked_type is True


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

    def test_unsafe_on_its_own_line_is_rejected(self, env: LeanEnv) -> None:
        """Lean's grammar allows a newline between a modifier and `def`.

        A line-local text scan sees neither the modifier and the name together,
        and `unsafe` emits no axioms, so nothing else would catch this.
        """
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.unsafe_own_line", "factory_unsafe_own_line",
            source_file=FIXTURES / "unsafe_own_line.lean",
        )
        assert not result.passed
        assert any("unsafe" in v for v in result.violations), result.violations

    def test_partial_declaration_is_rejected(self, env: LeanEnv) -> None:
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.partial_decl", "factory_partial_fn",
            source_file=FIXTURES / "partial_decl.lean",
        )
        assert not result.passed
        assert any("partial" in v for v in result.violations), result.violations

    def test_stale_artifact_is_not_trusted(self, env: LeanEnv, lean_project: Path) -> None:
        """`lake env lean` never builds — so the verifier must build.

        Build an honest proof, rewrite the source to a `sorry` cheat WITHOUT
        rebuilding, then verify. Measured before the fix: `#print axioms`
        answered from the previous artifact and the cheat passed.
        """
        stem = "factory_stale_probe"
        module = f"{FIXTURE_MODULE}.{stem}"
        src = lean_project / "FactoryMath" / "Fixtures" / f"{stem}.lean"
        artifacts = lean_project / ".lake" / "build" / "lib" / "lean" / "FactoryMath" / "Fixtures"
        try:
            src.write_text(f"theorem {stem} : 1 + 1 = 2 := rfl\n", encoding="utf-8")
            build = subprocess.run(
                ["lake", "build", module],
                cwd=lean_project,
                capture_output=True,
                text=True,
                timeout=600,
            )
            assert build.returncode == 0, build.stdout

            # The cheat lands on disk; nothing rebuilds it.
            src.write_text(f"theorem {stem} : 1 + 1 = 3 := by sorry\n", encoding="utf-8")

            result = verify_declaration(env, module, stem, source_file=src)
            assert not result.passed
            assert any("sorryAx" in v for v in result.violations), result.violations
        finally:
            src.unlink(missing_ok=True)
            for artifact in artifacts.glob(f"{stem}.*"):
                artifact.unlink(missing_ok=True)

    def test_type_mismatch_is_rejected(self, env: LeanEnv) -> None:
        """A proof of a weaker statement must not pass as the target."""
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.honest", "factory_honest",
            expected_type="1 + 1 = 3",
            source_file=FIXTURES / "honest.lean",
        )
        assert not result.passed
        assert any("type" in v.lower() for v in result.violations)
        # Lean's own words, not the hardcoded prefix: the real type of the
        # declaration appears only if the message came back from Lean.
        assert any("1 + 1 = 2" in v for v in result.violations), result.violations
