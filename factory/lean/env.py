"""Lean invocation — the single place that knows how to run Lean.

Everything downstream (checker, verifier) goes through LeanEnv rather than
shelling out itself, so there is exactly one thing to change when the
toolchain, the Lake version, or the sandboxing story moves.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import structlog

log = structlog.get_logger()

_LAKEFILES = ("lakefile.toml", "lakefile.lean")

#: A warm single-module `lake build` is seconds; a cold mathlib build is an
#: hour. This bounds the pathological case without failing the ordinary one.
_BUILD_TIMEOUT = 1800.0


class LeanNotFoundError(Exception):
    """Raised when a directory is not the root of a Lake project."""


def find_lean_root(start: Path) -> Path | None:
    """Walk upward from *start* looking for a Lake project root.

    Returns None rather than raising: "this project has no Lean" is an
    ordinary answer for a factory that also manages non-Lean projects.
    """
    current = start.resolve()
    for candidate in (current, *current.parents):
        if any((candidate / name).is_file() for name in _LAKEFILES):
            return candidate
    return None


class LeanEnv:
    """A resolved Lake project root plus the ability to run Lean inside it."""

    def __init__(self, root: Path) -> None:
        if not any((root / name).is_file() for name in _LAKEFILES):
            raise LeanNotFoundError(f"no lakefile in {root}")
        self.root = root

    def command_prefix(self) -> list[str]:
        """The argv prefix that runs Lean with the project's dependencies on path."""
        return ["lake", "env", "lean"]

    def run_lean(
        self,
        file: Path,
        *,
        json_output: bool = True,
        timeout: float = 300.0,
    ) -> tuple[int, str, str]:
        """Compile *file* and return (returncode, stdout, stderr)."""
        cmd = self.command_prefix()
        if json_output:
            cmd.append("--json")
        cmd.append(str(file))
        log.debug("lean.run", cmd=cmd, cwd=str(self.root))
        proc = subprocess.run(
            cmd,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr

    def build_module(
        self,
        module: str,
        *,
        timeout: float = _BUILD_TIMEOUT,
    ) -> tuple[int, str, str]:
        """Build *module* with Lake and return (returncode, stdout, stderr).

        `lake env lean` sets up an environment but never builds, so `import M`
        binds whatever `.olean` is already on disk. Anything that needs its
        answer to describe the source as it stands now has to build first.
        """
        cmd = ["lake", "build", module]
        log.debug("lean.build", cmd=cmd, cwd=str(self.root))
        proc = subprocess.run(
            cmd,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr

    def run_snippet(
        self,
        source: str,
        *,
        timeout: float = 300.0,
    ) -> tuple[int, str, str]:
        """Compile *source* as a throwaway file inside the project root.

        The file must live under the root so that `import` resolution sees the
        project's dependencies — a snippet in /tmp cannot import Mathlib.
        """
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".lean",
            prefix="factory_snippet_",
            dir=self.root,
            delete=False,
        )
        handle.write(source)
        handle.close()
        path = Path(handle.name)
        try:
            return self.run_lean(path, json_output=False, timeout=timeout)
        finally:
            path.unlink(missing_ok=True)
