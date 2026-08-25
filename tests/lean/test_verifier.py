"""Tests for the proof verification trust root."""

from __future__ import annotations

import itertools
import subprocess
from collections.abc import Iterator, Sequence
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


#: One `run_snippet` result, or one per call consumed in order.
SnippetResults = tuple[int, str, str] | Sequence[tuple[int, str, str]]


def _stub_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    snippet_result: SnippetResults,
    *,
    build_result: tuple[int, str, str] = (0, "", ""),
    sources: list[str] | None = None,
) -> LeanEnv:
    """A LeanEnv with both Lean entry points stubbed. No toolchain required.

    *snippet_result* is either a single result reused by every harness, or a
    sequence consumed one per `run_snippet` call, in the order
    `verify_declaration` issues them: axioms, then the safe-code probe, then
    the optional type harness.

    Per-call results are not a convenience. A single shared tuple is consumed
    by the FIRST harness, so a test aiming a failure at a later one instead
    exercises the axiom harness and its early return — passing for the wrong
    reason while appearing to cover the check it names.

    *sources*, if given, collects the harness text of each call so a test can
    assert which harnesses actually ran.
    """
    (tmp_path / "lakefile.toml").write_text("")
    env = LeanEnv(tmp_path)

    results: Iterator[tuple[int, str, str]]
    if isinstance(snippet_result, tuple):
        results = itertools.repeat(snippet_result)
    else:
        results = iter(snippet_result)

    def _snippet(source: str, **kw: object) -> tuple[int, str, str]:
        if sources is not None:
            sources.append(source)
        try:
            return next(results)
        except StopIteration:  # pragma: no cover - a test-authoring mistake
            raise AssertionError(
                "verify_declaration made more run_snippet calls than this test supplied"
            ) from None

    monkeypatch.setattr(env, "run_snippet", _snippet)
    monkeypatch.setattr(env, "build_module", lambda *a, **kw: build_result)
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
        cannot see them — only the kernel probe can.

        The axiom harness is given a CLEAN result on purpose. Handing the
        failure to every call instead lets the axiom harness consume it and
        early-return, so the probe never runs and the test passes on the
        compile-failure path while claiming to cover this one.
        """
        env = _stub_env(
            tmp_path,
            monkeypatch,
            [
                (0, CLEAN_AXIOM_OUTPUT, ""),
                (1, "(kernel) invalid declaration, it uses unsafe declaration", ""),
            ],
        )
        result = verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert not result.passed
        assert any(
            "not referenceable from safe code" in v for v in result.violations
        ), result.violations
        # The axiom side was clean, so nothing but the probe can have rejected it.
        assert result.axioms == []
        assert not any("axiom" in v for v in result.violations), result.violations

    def test_safe_code_probe_is_actually_issued(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Pin the harness itself, not just its effect.

        `noncomputable` is load-bearing: a plain `example := @decl` fails on
        legitimate noncomputable declarations, which are everywhere in mathlib.
        """
        sources: list[str] = []
        env = _stub_env(tmp_path, monkeypatch, (0, CLEAN_AXIOM_OUTPUT, ""), sources=sources)
        verify_declaration(
            env, FIXTURE_MODULE, "factory_honest", source_file=FIXTURES / "honest.lean"
        )
        assert any(
            "noncomputable example := @factory_honest" in s for s in sources
        ), sources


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
        monkeypatch.setattr(env, "build_module", _build)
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
        """Both defences must fire, and each is asserted separately.

        `unsafe` emits no axioms, so the whitelist cannot see it. Asserting
        only `"unsafe" in v` would be satisfied by the textual scan alone, and
        check 3 — the kernel-level defence this module calls primary — could
        then be deleted with the suite still green.
        """
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.unsafe_decl", "factory_unsafe_fn",
            source_file=FIXTURES / "unsafe_decl.lean",
        )
        assert not result.passed
        assert set(result.axioms) <= AXIOM_WHITELIST, "the axiom check cannot see unsafe"
        # check 3, kernel-side, independent of source layout
        assert any(
            "not referenceable from safe code" in v for v in result.violations
        ), result.violations
        # check 4, textual
        assert any("forbidden modifier 'unsafe'" in v for v in result.violations)

    def test_unsafe_on_its_own_line_is_rejected(self, env: LeanEnv) -> None:
        """Lean's grammar allows a newline between a modifier and `def`.

        The kernel probe does not care about layout at all; the textual scan
        handles this particular layout by walking back over modifier-only
        lines. Both are asserted, so neither can quietly stop working.
        """
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.unsafe_own_line", "factory_unsafe_own_line",
            source_file=FIXTURES / "unsafe_own_line.lean",
        )
        assert not result.passed
        assert any(
            "not referenceable from safe code" in v for v in result.violations
        ), result.violations
        assert any("forbidden modifier 'unsafe'" in v for v in result.violations)

    def test_partial_declaration_is_rejected(self, env: LeanEnv) -> None:
        """`partial` reaches neither the axiom list nor the kernel probe.

        Lean rejects `partial theorem` outright and `partial def` requires an
        inhabited type, so it cannot inhabit a false Prop. The textual scan is
        the only thing that reports it, and that is enough.
        """
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.partial_decl", "factory_partial_fn",
            source_file=FIXTURES / "partial_decl.lean",
        )
        assert not result.passed
        assert any("forbidden modifier 'partial'" in v for v in result.violations), (
            result.violations
        )

    def test_implemented_by_declaration_is_rejected(self, env: LeanEnv) -> None:
        """`@[implemented_by]` swaps the compiled code, not the kernel term.

        Measured: it emits no axioms and passes the safe-code probe, so the
        textual scan is the only check that sees it. It is in the corpus
        because the corpus records which attacks were considered, not only
        which ones are dangerous.
        """
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.implemented_by", "factory_impl_slow",
            source_file=FIXTURES / "implemented_by.lean",
        )
        assert not result.passed
        assert any("implemented_by" in v for v in result.violations), result.violations
        assert set(result.axioms) <= AXIOM_WHITELIST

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
