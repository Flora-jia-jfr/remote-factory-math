"""Tests for Lean environment discovery and invocation."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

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


class TestBuildModule:
    """`lake env lean` never builds, so callers that need current source need this.

    Argv-level tests only — the real build behaviour is covered by the slow
    tests in test_verifier.py.
    """

    @staticmethod
    def _capture(monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any]) -> None:
        def _fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            seen.update(cmd=cmd, **kwargs)
            return subprocess.CompletedProcess(cmd, 0, "Build completed successfully.", "")

        monkeypatch.setattr(subprocess, "run", _fake_run)

    def test_composes_lake_build_argv(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        result = LeanEnv(tmp_path).build_module("FactoryMath.Fixtures.honest")

        assert seen["cmd"] == ["lake", "build", "FactoryMath.Fixtures.honest"]
        assert seen["cwd"] == tmp_path
        assert result == (0, "Build completed successfully.", "")

    def test_runs_in_the_project_root_and_captures_both_streams(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).build_module("FactoryMath")

        assert seen["capture_output"] is True
        assert seen["text"] is True

    def test_default_timeout_bounds_a_cold_build(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A cold mathlib build is an hour; the default must not cut it short."""
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).build_module("FactoryMath")

        assert seen["timeout"] == 1800.0

    def test_timeout_is_forwarded(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).build_module("FactoryMath", timeout=12.5)

        assert seen["timeout"] == 12.5

    def test_returns_the_failure_code_rather_than_raising(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A failed build is an answer the caller turns into a violation."""
        (tmp_path / "lakefile.toml").write_text("")

        def _fail(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(cmd, 1, "error: build failed", "")

        monkeypatch.setattr(subprocess, "run", _fail)

        assert LeanEnv(tmp_path).build_module("Nope") == (1, "error: build failed", "")
