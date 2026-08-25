"""Lean file checking — compile a file and structure its diagnostics.

`lake env lean --json` emits one JSON object per diagnostic on stdout. Anything
that is not parseable JSON is ignored rather than fatal: the exact shape of
Lean's output has changed across versions, and a parser that crashes on an
unexpected line is worse than one that reports what it understood.
"""

from __future__ import annotations

import json
from pathlib import Path

import structlog
from pydantic import BaseModel, ConfigDict

from factory.lean.env import LeanEnv

log = structlog.get_logger()

#: Lean tags sorry diagnostics with this `kind`. Measured on 4.33.1 — see
#: docs/superpowers/notes/2026-08-25-lean-env-spike.md.
_SORRY_KIND = "hasSorry"
_SORRY_MARKER = "sorry"


def _is_sorry(diag: dict[str, object]) -> bool:
    """True if *diag* reports a declaration using sorry.

    When Lean supplies a structured `kind`, that is the answer and the message
    text is not consulted — a warning whose prose merely mentions "sorry" (or
    "sorryAx") is not a sorry. The substring match is the fallback for Lean
    versions that omit `kind` entirely, where it is the only signal available.
    """
    kind = diag.get("kind")
    if kind is not None:
        return kind == _SORRY_KIND
    return _SORRY_MARKER in str(diag.get("data", "")).lower()


class CheckResult(BaseModel):
    """Structured result of compiling one Lean file."""

    model_config = ConfigDict(strict=True, extra="forbid")

    ok: bool
    errors: list[str] = []
    warnings: list[str] = []
    sorries: list[str] = []


def _format(diag: dict[str, object]) -> str:
    pos = diag.get("pos", {})
    line = pos.get("line", "?") if isinstance(pos, dict) else "?"
    col = pos.get("column", "?") if isinstance(pos, dict) else "?"
    return f"{line}:{col}: {diag.get('data', '')}"


def parse_diagnostics(stdout: str) -> CheckResult:
    """Parse `lake env lean --json` stdout into a CheckResult."""
    errors: list[str] = []
    warnings: list[str] = []
    sorries: list[str] = []

    for raw in stdout.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            diag = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(diag, dict):
            continue
        severity = diag.get("severity", "")
        rendered = _format(diag)
        if severity == "error":
            errors.append(rendered)
        elif severity == "warning":
            warnings.append(rendered)
            if _is_sorry(diag):
                sorries.append(rendered)

    return CheckResult(ok=not errors, errors=errors, warnings=warnings, sorries=sorries)


def check_file(env: LeanEnv, file: Path) -> CheckResult:
    """Compile *file* inside *env* and return structured diagnostics."""
    code, stdout, stderr = env.run_lean(file, json_output=True)
    result = parse_diagnostics(stdout)
    if code != 0 and result.ok:
        # Lean failed for a reason that produced no JSON diagnostic — a missing
        # import, a Lake failure. Surfacing stderr beats reporting a clean file.
        result = CheckResult(
            ok=False,
            errors=[stderr.strip()[:600] or f"lean exited {code} with no diagnostics"],
            warnings=result.warnings,
            sorries=result.sorries,
        )
    log.info("lean.check", file=str(file), ok=result.ok, errors=len(result.errors))
    return result
