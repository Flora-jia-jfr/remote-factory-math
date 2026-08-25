"""Tests for Lean project bootstrap."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from factory.lean.setup import (
    LEAN_TOOLCHAIN,
    MATHLIB_REV,
    render_lakefile,
    render_mcp_config,
    write_scaffold,
)
from tests.conftest import _pending_fixture_imports


class TestPinnedVersions:
    """The constants must equal what the environment spike actually measured.

    Shape checks alone are not enough: a plausible-looking placeholder
    (`"leanprover/lean4:v0.0.0"`, `"0" * 40`) satisfies every shape rule while
    pinning nothing. The exact values are the assertion.
    """

    def test_toolchain_is_the_measured_one(self) -> None:
        assert LEAN_TOOLCHAIN == "leanprover/lean4:v4.33.1"

    def test_mathlib_rev_is_the_measured_one(self) -> None:
        assert MATHLIB_REV == "0df444a360eaa60ab8c11dca51a86af692955474"

    def test_toolchain_is_pinned_not_floating(self) -> None:
        assert LEAN_TOOLCHAIN.startswith("leanprover/lean4:v")
        assert "stable" not in LEAN_TOOLCHAIN
        assert "nightly" not in LEAN_TOOLCHAIN

    def test_mathlib_rev_is_a_full_sha(self) -> None:
        assert len(MATHLIB_REV) == 40
        assert all(c in "0123456789abcdef" for c in MATHLIB_REV)


class TestRenderLakefile:
    def test_contains_pinned_rev(self) -> None:
        out = render_lakefile(MATHLIB_REV)
        assert MATHLIB_REV in out
        assert "mathlib" in out

    def test_rejects_floating_rev(self) -> None:
        """A branch name instead of a SHA must be refused, not silently accepted."""
        import pytest

        with pytest.raises(ValueError, match="40-character"):
            render_lakefile("main")


class TestRenderMcpConfig:
    def test_declares_lean_lsp_server(self, tmp_path: Path) -> None:
        cfg = render_mcp_config(tmp_path)
        assert "mcpServers" in cfg
        assert "lean-lsp" in cfg["mcpServers"]  # type: ignore[index]

    def test_points_at_the_lean_root(self, tmp_path: Path) -> None:
        cfg = render_mcp_config(tmp_path)
        server = cfg["mcpServers"]["lean-lsp"]  # type: ignore[index]
        assert str(tmp_path) in json.dumps(server)


class TestWriteScaffold:
    def test_creates_lakefile_and_toolchain(self, tmp_path: Path) -> None:
        root = write_scaffold(tmp_path)
        assert (root / "lakefile.toml").is_file()
        assert (root / "lean-toolchain").read_text().strip() == LEAN_TOOLCHAIN

    def test_writes_mcp_json_under_dot_factory(self, tmp_path: Path) -> None:
        write_scaffold(tmp_path)
        cfg = json.loads((tmp_path / ".factory" / "mcp.json").read_text())
        assert "lean-lsp" in cfg["mcpServers"]

    def test_is_idempotent(self, tmp_path: Path) -> None:
        first = write_scaffold(tmp_path)
        second = write_scaffold(tmp_path)
        assert first == second


class TestPendingFixtureImportsDedup:
    """Regression test for a prefix-substring bug caught in review.

    `_install_lean_fixtures` decides which fixture imports are missing from
    `FactoryMath.lean` by delegating to `_pending_fixture_imports`. A naive substring
    check (`f"import FactoryMath.Fixtures.{stem}" not in existing_text`) has a prefix bug:
    if the file already contains the line `import FactoryMath.Fixtures.sorry_direct`, the
    shorter string `"import FactoryMath.Fixtures.sorry"` IS a substring of that line, so a
    stem of `"sorry"` would look already-imported and never get added — even though no
    line importing exactly `FactoryMath.Fixtures.sorry` exists. That fixture would then
    never be built, since Lake only builds what `FactoryMath.lean` transitively imports.
    """

    def test_prefix_stem_is_not_treated_as_already_imported(self, tmp_path: Path) -> None:
        index = tmp_path / "FactoryMath.lean"
        index.write_text("import FactoryMath.Basic\nimport FactoryMath.Fixtures.sorry_direct\n")

        missing = _pending_fixture_imports(index.read_text(), ["sorry"])

        assert missing == ["import FactoryMath.Fixtures.sorry"]

    def test_exact_match_is_still_deduped(self, tmp_path: Path) -> None:
        index = tmp_path / "FactoryMath.lean"
        index.write_text("import FactoryMath.Basic\nimport FactoryMath.Fixtures.sorry_direct\n")

        missing = _pending_fixture_imports(index.read_text(), ["sorry_direct"])

        assert missing == []


class TestInstallLeanFixturesBuildFailure:
    """A broken fixture corpus must FAIL the run, not vanish via skip.

    `_install_lean_fixtures` used to call `pytest.skip(...)` when its `lake build` step
    returned non-zero. That is the right answer to "this machine has no Lean" — but by the
    time this function runs, `lean_project` has already confirmed `lake` is on PATH and
    provisioning succeeded, so a non-zero exit here means the corpus itself won't compile.
    Skipping in that case removes every slow trust-root test that depends on the corpus
    from the run while pytest still reports green — indistinguishable from "everything is
    fine" for the one thing those tests exist to check. It must fail loudly instead.

    `subprocess.run` is stubbed so this never provisions or builds anything real.

    Deliberately does NOT use `pytest.raises(pytest.fail.Exception)`: that would let a
    regression back to `pytest.skip` pass silently too, since an uncaught `Skipped`
    escaping the `with` block just marks *this* test SKIPPED rather than failing it —
    exactly the disappearing-test failure mode this test exists to catch. Catching both
    outcome exceptions and asserting on which one fired makes a skip a hard assertion
    failure here instead.
    """

    def test_build_failure_fails_not_skips(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import subprocess

        from tests.conftest import _install_lean_fixtures

        def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            assert cmd == ["lake", "build"]
            return subprocess.CompletedProcess(
                cmd, returncode=1, stdout="", stderr="error: unknown identifier 'factory_honest'"
            )

        monkeypatch.setattr(subprocess, "run", _fake_run)

        outcome = "returned normally"
        try:
            _install_lean_fixtures(tmp_path)
        except pytest.fail.Exception:
            outcome = "failed"
        except pytest.skip.Exception:
            outcome = "skipped"

        assert outcome == "failed", (
            f"_install_lean_fixtures must FAIL on a broken corpus, not skip or pass "
            f"silently; got: {outcome}"
        )
