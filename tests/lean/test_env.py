"""Tests for Lean environment discovery and invocation."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.lean.env import LeanEnv, LeanNotFoundError, find_lean_root


class TestFindLeanRoot:
    def test_none_when_absent(self, tmp_path: Path) -> None:
        assert find_lean_root(tmp_path) is None

    def test_finds_lakefile_toml_in_place(self, tmp_path: Path) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        assert find_lean_root(tmp_path) == tmp_path

    def test_finds_lakefile_lean_in_place(self, tmp_path: Path) -> None:
        (tmp_path / "lakefile.lean").write_text("")
        assert find_lean_root(tmp_path) == tmp_path

    def test_walks_upward(self, tmp_path: Path) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        nested = tmp_path / "a" / "b" / "c"
        nested.mkdir(parents=True)
        assert find_lean_root(nested) == tmp_path

    def test_stops_at_filesystem_root(self, tmp_path: Path) -> None:
        nested = tmp_path / "deep"
        nested.mkdir()
        assert find_lean_root(nested) is None


class TestLeanEnvConstruction:
    def test_rejects_root_without_lakefile(self, tmp_path: Path) -> None:
        with pytest.raises(LeanNotFoundError, match="no lakefile"):
            LeanEnv(tmp_path)

    def test_accepts_root_with_lakefile(self, tmp_path: Path) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        assert LeanEnv(tmp_path).root == tmp_path

    def test_command_prefix_uses_lake_env_lean(self, tmp_path: Path) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        assert LeanEnv(tmp_path).command_prefix() == ["lake", "env", "lean"]
