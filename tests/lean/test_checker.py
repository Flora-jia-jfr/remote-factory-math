"""Tests for Lean file checking."""

from __future__ import annotations

from factory.lean.checker import CheckResult, parse_diagnostics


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
