"""Lean project bootstrap — provision a pinned, cache-warm Lean environment.

Two properties are non-negotiable:

1. **The mathlib revision is pinned to a commit SHA.** A floating `main` makes
   every cross-experiment comparison invalid, and cross-experiment comparison is
   the entire premise of the factory's experiment store.
2. **The cache is warm.** A cold mathlib build is an hour; an agent that pays
   that on every cold start is unusable.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger()

# Measured by the environment spike — see
# docs/superpowers/notes/2026-08-25-lean-env-spike.md
# Do not "update" these casually: changing MATHLIB_REV invalidates every
# cross-experiment comparison in .factory/results.tsv.
LEAN_TOOLCHAIN = "leanprover/lean4:v4.33.1"
MATHLIB_REV = "0df444a360eaa60ab8c11dca51a86af692955474"

_LEAN_SUBDIR = "lean"


def render_lakefile(mathlib_rev: str) -> str:
    """Render a lakefile.toml pinning mathlib to *mathlib_rev*."""
    if len(mathlib_rev) != 40 or not all(c in "0123456789abcdef" for c in mathlib_rev):
        raise ValueError(
            f"mathlib rev must be a 40-character commit SHA, got {mathlib_rev!r}"
        )
    return f"""\
name = "factorymath"
defaultTargets = ["FactoryMath"]

[[require]]
name = "mathlib"
scope = "leanprover-community"
rev = "{mathlib_rev}"

[[lean_lib]]
name = "FactoryMath"
"""


def render_mcp_config(lean_root: Path) -> dict[str, Any]:
    """Render the .factory/mcp.json content declaring the lean-lsp server."""
    return {
        "mcpServers": {
            "lean-lsp": {
                "command": "uvx",
                "args": ["lean-lsp-mcp"],
                "cwd": str(lean_root),
                "env": {"LEAN_PROJECT_PATH": str(lean_root), "LEAN_REPL": "true"},
            }
        }
    }


def write_scaffold(project_path: Path) -> Path:
    """Write the Lean project scaffold and MCP config. Idempotent.

    Returns the Lean project root.
    """
    root = project_path / _LEAN_SUBDIR
    (root / "FactoryMath").mkdir(parents=True, exist_ok=True)
    (root / "lakefile.toml").write_text(render_lakefile(MATHLIB_REV))
    (root / "lean-toolchain").write_text(f"{LEAN_TOOLCHAIN}\n")
    basic = root / "FactoryMath" / "Basic.lean"
    if not basic.exists():
        basic.write_text("import Mathlib\n")
    lib = root / "FactoryMath.lean"
    if not lib.exists():
        lib.write_text("import FactoryMath.Basic\n")

    factory_dir = project_path / ".factory"
    factory_dir.mkdir(parents=True, exist_ok=True)
    (factory_dir / "mcp.json").write_text(
        json.dumps(render_mcp_config(root), indent=2) + "\n"
    )
    log.info("lean.scaffold_written", root=str(root))
    return root


def setup_lean_project(project_path: Path, *, run_cache: bool = True) -> Path:
    """Full bootstrap: scaffold, resolve deps, pull the prebuilt cache, build.

    *run_cache=False* skips the network-bound steps — used by tests that only
    care about the scaffold.
    """
    root = write_scaffold(project_path)
    if not run_cache:
        return root

    for cmd in (["lake", "update"], ["lake", "exe", "cache", "get"], ["lake", "build"]):
        log.info("lean.setup_step", cmd=cmd)
        proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=3600)
        if proc.returncode != 0:
            raise RuntimeError(
                f"`{' '.join(cmd)}` failed in {root}: {proc.stderr.strip()[:600]}"
            )
    return root
