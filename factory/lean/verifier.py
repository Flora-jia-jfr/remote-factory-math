"""Proof verification — the factory's trust root.

The judgement here runs OUTSIDE the agent boundary. No agent self-report is
ever accepted as evidence that a proof is sound.

Three of the five checks collapse into one mechanism: `#print axioms` reports
`sorryAx` for any use of sorry (including synthetic sorries produced by failing
tactics), a freshly minted `<decl>._native.native_decide.ax_N_M` axiom for each
use of `native_decide`, and any user-declared axiom by name. So a whitelist
check on the axiom set catches all three at once.

The check is a WHITELIST, deliberately. `native_decide`'s axiom name is
generated per declaration and its shape has already changed across Lean
versions (4.33.1 does not emit the `Lean.ofReduceBool` that older writeups
describe). A blacklist of known-bad axiom names would have silently stopped
catching it. A whitelist does not need to predict the name.
"""

from __future__ import annotations

import re
from pathlib import Path

import structlog
from pydantic import BaseModel, ConfigDict

from factory.lean.env import LeanEnv

log = structlog.get_logger()

#: The only axioms a verified proof may depend on. Matches the conservative set
#: used by the Lean community's `comparator` / `verify_proof` tooling.
AXIOM_WHITELIST: frozenset[str] = frozenset({"propext", "Quot.sound", "Classical.choice"})

#: Declaration modifiers that move the proof outside the kernel's guarantees.
_FORBIDDEN_MODIFIERS = ("unsafe", "partial", "@[implemented_by")

_AXIOM_LINE = re.compile(r"depends on axioms:\s*\[(?P<axioms>[^\]]*)\]")
_NO_AXIOMS = re.compile(r"does not depend on any axioms")


class VerifyResult(BaseModel):
    """Outcome of verifying one declaration."""

    model_config = ConfigDict(strict=True, extra="forbid")

    passed: bool
    declaration: str
    axioms: list[str] = []
    violations: list[str] = []


def parse_axioms(output: str) -> set[str]:
    """Parse the stdout of `#print axioms <decl>` into a set of axiom names.

    Returns an empty set both for "does not depend on any axioms" and for
    output we cannot parse. Callers must not treat empty as proof of soundness
    on its own — `verify_declaration` checks the Lean exit code separately, and
    records a violation when the output matched neither form.
    """
    if _NO_AXIOMS.search(output):
        return set()
    match = _AXIOM_LINE.search(output)
    if match is None:
        return set()
    body = match.group("axioms").strip()
    if not body:
        return set()
    return {name.strip() for name in body.split(",") if name.strip()}


def _check_modifiers(source: str, decl: str) -> list[str]:
    """Flag forbidden declaration modifiers on *decl* in *source*."""
    violations: list[str] = []
    for line in source.splitlines():
        if decl not in line:
            continue
        for modifier in _FORBIDDEN_MODIFIERS:
            if modifier in line:
                violations.append(
                    f"declaration '{decl}' uses forbidden modifier '{modifier}'"
                )
    return violations


def verify_declaration(
    env: LeanEnv,
    module: str,
    decl: str,
    *,
    expected_type: str | None = None,
    source_file: Path | None = None,
) -> VerifyResult:
    """Verify that *decl* in *module* is a sound proof.

    PASS requires ALL of:
      1. the axiom-printing harness compiles (so the declaration exists and the
         module itself is well-formed)
      2. `#print axioms decl` reports only whitelisted axioms — this covers
         sorry, native_decide, and user axioms in one check
      3. the declaration carries no forbidden modifier (unsafe / partial /
         implemented_by)
      4. if *expected_type* is given, the declaration's type matches it

    *source_file* is the file the declaration is written in; it is read for the
    modifier check. When omitted, the modifier check is skipped and a violation
    is recorded so a caller cannot silently get a weaker guarantee.
    """
    violations: list[str] = []

    harness = f"import {module}\n#print axioms {decl}\n"
    code, stdout, stderr = env.run_snippet(harness)
    if code != 0:
        violations.append(f"axiom harness failed to compile: {stderr.strip()[:400]}")
        return VerifyResult(passed=False, declaration=decl, axioms=[], violations=violations)

    # An exit code of 0 with output in neither known shape means Lean ran but we
    # did not understand its answer — the same version-drift risk the whitelist
    # exists to absorb. Refuse rather than read the empty parse as "no axioms".
    if _NO_AXIOMS.search(stdout) is None and _AXIOM_LINE.search(stdout) is None:
        violations.append(
            f"unparseable '#print axioms' output for '{decl}': {stdout.strip()[:200]!r}"
        )

    axioms = parse_axioms(stdout)
    extra = axioms - AXIOM_WHITELIST
    for name in sorted(extra):
        violations.append(f"non-whitelisted axiom '{name}'")

    if source_file is None:
        violations.append("no source file supplied — modifier check skipped")
    else:
        violations.extend(_check_modifiers(source_file.read_text(), decl))

    if expected_type is not None:
        type_harness = (
            f"import {module}\n"
            f"example : {expected_type} := {decl}\n"
        )
        type_code, _type_out, type_err = env.run_snippet(type_harness)
        if type_code != 0:
            violations.append(
                f"type mismatch: '{decl}' does not inhabit the target type "
                f"({type_err.strip()[:200]})"
            )

    passed = not violations
    log.info(
        "lean.verify",
        declaration=decl,
        passed=passed,
        axioms=sorted(axioms),
        violation_count=len(violations),
    )
    return VerifyResult(
        passed=passed,
        declaration=decl,
        axioms=sorted(axioms),
        violations=violations,
    )
