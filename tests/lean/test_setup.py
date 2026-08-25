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
