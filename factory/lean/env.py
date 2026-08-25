"""Lean invocation — the single place that runs Lean ON SOURCE.

Everything downstream (checker, verifier) goes through LeanEnv rather than
shelling out itself, so there is exactly one thing to change when the
toolchain, the Lake version, or the sandboxing story moves.

"On source" is the whole of the claim, and it is deliberately narrower than
"knows how to run Lean". `factory/lean/setup.py` shells out to `lake update`,
`lake exe cache get` and `lake build` itself, and a `LeanEnv` is already
constructible by then — `setup_lean_project` calls `write_scaffold` first, so
the lakefile exists. The wider claim was therefore not true, and this is the
honest version of it rather than a bug to fix.

The line is drawn at what the trust root depends on. `build_module` is on the
verification path: `verify_declaration` cannot trust an `.olean` it did not
just rebuild, so the build has to be reachable from the same object the
harnesses go through. (That is why `_lake_build` moved out of `verifier.py` —
consolidating what runs Lean on the source under test.) `setup.py`'s three
commands are a one-time installer that runs before any verification exists to
serve: they resolve dependencies and download a 6.5 GB cache over the network.
Moving them here would give the trust root's single chokepoint an unrelated
second job and a network dependency, which is the opposite of what the
chokepoint is for.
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
        """Compile *file* and return (returncode, stdout, stderr).

        `cwd=self.root` is the load-bearing part of this call, not a tidiness
        choice: `lake env` locates the project from the working directory and
        puts ABSOLUTE package build directories on LEAN_PATH. Run from anywhere
        else it falls back to the bare toolchain search path and every mathlib
        or project import fails with "unknown module prefix". Measured on
        4.33.1; *file* itself may live anywhere.
        """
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

        `dir=self.root` is NOT what makes imports resolve — measured, and the
        earlier claim here that "a snippet in /tmp cannot import Mathlib" was
        wrong. `lake env` puts ABSOLUTE package build directories on LEAN_PATH,
        so a snippet in a temp directory outside the project imports both
        `Mathlib.Data.Nat.Prime.Basic` and the project's own
        `FactoryMath.Fixtures.honest` without complaint. What is load-bearing
        is `run_lean`'s `cwd=self.root`: `lake env` locates the project from
        the working directory, and run from anywhere else it falls back to the
        bare toolchain search path and every import fails with "unknown module
        prefix 'FactoryMath'". Both measured on 4.33.1 against the pinned
        project.

        The snippet is still written under the root, deliberately: it keeps
        everything a verification run touches inside the project tree, which is
        one directory to bind-mount when the Phase 2 containerisation lands
        (design spec §D1) and one place to look when a killed run leaves a
        `factory_snippet_*.lean` behind. That is a convention, not a
        requirement — `cwd=self.root` is the requirement.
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
