"""Tests for Lean project bootstrap."""

from __future__ import annotations

import json
from pathlib import Path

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
