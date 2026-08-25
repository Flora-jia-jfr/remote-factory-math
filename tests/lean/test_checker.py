"""Tests for Lean file checking."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.lean.checker import CheckResult, check_file, parse_diagnostics
from factory.lean.env import LeanEnv


class TestParseDiagnostics:
    def test_empty_output_is_clean(self) -> None:
        r = parse_diagnostics("")
        assert r.ok is True
        assert r.errors == []

    def test_error_diagnostic(self) -> None:
        line = '{"severity":"error","pos":{"line":3,"column":0},"data":"unknown identifier"}'
        r = parse_diagnostics(line)
        assert r.ok is False
        assert len(r.errors) == 1
        assert "unknown identifier" in r.errors[0]

    def test_warning_does_not_fail(self) -> None:
        line = '{"severity":"warning","pos":{"line":1,"column":0},"data":"unused variable"}'
        r = parse_diagnostics(line)
        assert r.ok is True
        assert len(r.warnings) == 1

    def test_sorry_warning_is_captured_separately(self) -> None:
        """The real shape Lean 4.33.1 emits — tagged with kind hasSorry."""
        line = (
            '{"severity":"warning","pos":{"line":2,"column":0},'
            '"kind":"hasSorry","data":"declaration uses `sorry`"}'
        )
        r = parse_diagnostics(line)
        assert len(r.sorries) == 1

    def test_sorry_detected_without_kind_tag(self) -> None:
        """Fallback path for Lean versions that omit `kind`."""
        line = (
            '{"severity":"warning","pos":{"line":2,"column":0},'
            '"data":"declaration uses \'sorry\'"}'
        )
        r = parse_diagnostics(line)
        assert len(r.sorries) == 1

    def test_unrelated_warning_is_not_a_sorry(self) -> None:
        """A warning that merely mentions the word must not count as a sorry."""
        line = (
            '{"severity":"warning","pos":{"line":1,"column":0},'
            '"kind":"[anonymous]","data":"consider replacing this with sorryAx-free proof"}'
        )
        r = parse_diagnostics(line)
        assert len(r.warnings) == 1
        assert r.sorries == []

    def test_non_json_lines_are_ignored(self) -> None:
        r = parse_diagnostics("some noise\n")
        assert r.ok is True

    def test_multiple_diagnostics(self) -> None:
        out = (
            '{"severity":"error","pos":{"line":1,"column":0},"data":"a"}\n'
            '{"severity":"warning","pos":{"line":2,"column":0},"data":"b"}\n'
        )
        r = parse_diagnostics(out)
        assert len(r.errors) == 1
        assert len(r.warnings) == 1
        assert r.ok is False


class TestCheckResultShape:
    def test_is_strict_model(self) -> None:
        r = CheckResult(ok=True, errors=[], warnings=[], sorries=[])
        assert r.ok is True


def _stub_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    run_lean_result: tuple[int, str, str],
) -> LeanEnv:
    """A LeanEnv with `run_lean` stubbed. No toolchain required.

    Follows the stubbing convention established in tests/lean/test_verifier.py's
    `_stub_env`: monkeypatch.setattr on the instance rather than a real Lean
    invocation.
    """
    (tmp_path / "lakefile.toml").write_text("")
    env = LeanEnv(tmp_path)
    monkeypatch.setattr(env, "run_lean", lambda *a, **kw: run_lean_result)
    return env


class TestCheckFile:
    """check_file's job beyond parse_diagnostics: react to a nonzero Lean exit
    that produced no JSON diagnostic — the missing-import / Lake-failure case,
    and the shape check_file is destined to gate a GateNode on."""

    def test_stderr_is_surfaced_when_exit_nonzero_with_no_diagnostic(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _stub_env(tmp_path, monkeypatch, (1, "", "some stderr text"))
        result = check_file(env, tmp_path / "foo.lean")
        assert result.ok is False
        assert result.errors == ["some stderr text"]

    def test_empty_stderr_falls_back_to_a_generic_message(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _stub_env(tmp_path, monkeypatch, (1, "", ""))
        result = check_file(env, tmp_path / "foo.lean")
        assert result.ok is False
        assert result.errors == ["lean exited 1 with no diagnostics"]

    def test_clean_exit_with_empty_stdout_is_ok(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The real success shape: Lean exits 0 with completely empty stdout."""
        env = _stub_env(tmp_path, monkeypatch, (0, "", ""))
        result = check_file(env, tmp_path / "foo.lean")
        assert result.ok is True
        assert result.errors == []

    def test_nonzero_exit_with_real_diagnostic_uses_the_diagnostic_not_stderr(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Pins the `and result.ok` half of check_file's guard.

        Lean can exit nonzero AND emit a real JSON diagnostic (an error is
        itself a nonzero-exit reason). Without `and result.ok`, loosening the
        guard to `if code != 0:` would clobber the parsed diagnostic with
        stderr noise here, and nothing else in this suite would notice.
        """
        diagnostic = (
            '{"severity":"error","pos":{"line":3,"column":0},"data":"unknown identifier"}'
        )
        env = _stub_env(tmp_path, monkeypatch, (1, diagnostic, "unrelated stderr noise"))
        result = check_file(env, tmp_path / "foo.lean")
        assert result.ok is False
        assert result.errors == ["3:0: unknown identifier"]
        assert "unrelated stderr noise" not in result.errors[0]
