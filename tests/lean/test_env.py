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


class TestRunLean:
    """Argv-level pins for the invocation every other Lean check goes through.

    `run_lean` is the single chokepoint: the verifier's three harnesses and the
    checker all end up here. Nothing was holding its argv, its `cwd`, or the
    `--json` switch, so any of them could be dropped with the fast suite green
    — and CI never runs the slow suite, because `lake` is absent there.
    """

    @staticmethod
    def _capture(monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any]) -> None:
        def _fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            seen.update(cmd=cmd, **kwargs)
            return subprocess.CompletedProcess(cmd, 0, "out", "err")

        monkeypatch.setattr(subprocess, "run", _fake_run)

    def test_json_output_is_requested_by_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`factory lean check` parses Lean's `--json` diagnostics, not prose."""
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        result = LeanEnv(tmp_path).run_lean(tmp_path / "a.lean")

        assert seen["cmd"] == ["lake", "env", "lean", "--json", str(tmp_path / "a.lean")]
        assert result == (0, "out", "err")

    def test_json_can_be_switched_off(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The verifier's harnesses read `#print axioms` prose, which `--json` hides."""
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).run_lean(tmp_path / "a.lean", json_output=False)

        assert "--json" not in seen["cmd"]
        assert seen["cmd"] == ["lake", "env", "lean", str(tmp_path / "a.lean")]

    def test_runs_in_the_project_root(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Measured: this is what makes `import Mathlib` resolve at all.

        `lake env` locates the project from the working directory and puts
        ABSOLUTE package build directories on LEAN_PATH. Run from anywhere
        else, `lake env lean` falls back to the bare toolchain search path and
        every mathlib import fails with "unknown module prefix".
        """
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).run_lean(tmp_path / "a.lean")

        assert seen["cwd"] == tmp_path

    def test_captures_both_streams_as_text(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`lake env lean` logs errors to stdout; dropping either stream loses the reason."""
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).run_lean(tmp_path / "a.lean")

        assert seen["capture_output"] is True
        assert seen["text"] is True

    def test_timeout_defaults_and_forwards(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).run_lean(tmp_path / "a.lean")
        assert seen["timeout"] == 300.0

        LeanEnv(tmp_path).run_lean(tmp_path / "a.lean", timeout=7.5)
        assert seen["timeout"] == 7.5

    def test_returns_the_failure_code_rather_than_raising(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "lakefile.toml").write_text("")

        def _fail(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(cmd, 1, "error: bad proof", "")

        monkeypatch.setattr(subprocess, "run", _fail)

        assert LeanEnv(tmp_path).run_lean(tmp_path / "a.lean") == (1, "error: bad proof", "")


class TestRunSnippet:
    """The verifier builds all three of its harnesses through this."""

    @staticmethod
    def _capture(monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any]) -> None:
        def _fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            # Read the snippet back while it still exists — run_snippet unlinks
            # it in a `finally`, so a test cannot inspect it afterwards.
            seen.update(cmd=cmd, source=Path(cmd[-1]).read_text(), **kwargs)
            return subprocess.CompletedProcess(cmd, 0, "snippet out", "")

        monkeypatch.setattr(subprocess, "run", _fake_run)

    def test_source_reaches_lean_verbatim(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        result = LeanEnv(tmp_path).run_snippet("import M\n#print axioms d\n")

        assert seen["source"] == "import M\n#print axioms d\n"
        assert result == (0, "snippet out", "")

    def test_snippet_is_a_dot_lean_file_under_the_project_root(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`dir=self.root` — a convention, not a requirement; see the docstring.

        Pinned anyway because the choice is deliberate: everything a
        verification run touches stays inside the project tree.
        """
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).run_snippet("example := 1\n")

        written = Path(seen["cmd"][-1])
        assert written.parent == tmp_path
        assert written.suffix == ".lean"

    def test_json_is_off_so_print_axioms_prose_survives(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`--json` wraps the message log; the verifier's regexes read prose."""
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).run_snippet("example := 1\n")

        assert "--json" not in seen["cmd"]

    def test_snippet_is_removed_afterwards(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A verify run issues three snippets; leaving them accumulates in the repo."""
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).run_snippet("example := 1\n")

        assert not Path(seen["cmd"][-1]).exists()
        assert list(tmp_path.glob("factory_snippet_*")) == []

    def test_snippet_is_removed_even_when_lean_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A timeout is the realistic case, and it must not leave litter behind."""
        (tmp_path / "lakefile.toml").write_text("")

        def _timeout(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            raise subprocess.TimeoutExpired(cmd, 1.0)

        monkeypatch.setattr(subprocess, "run", _timeout)

        with pytest.raises(subprocess.TimeoutExpired):
            LeanEnv(tmp_path).run_snippet("example := 1\n")

        assert list(tmp_path.glob("factory_snippet_*")) == []

    def test_timeout_is_forwarded(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        seen: dict[str, Any] = {}
        self._capture(monkeypatch, seen)

        LeanEnv(tmp_path).run_snippet("example := 1\n", timeout=9.5)

        assert seen["timeout"] == 9.5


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
