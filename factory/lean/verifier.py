"""Proof verification — the factory's trust root.

The judgement here is made OUTSIDE the agent: no agent self-report is ever
accepted as evidence that a proof is sound. That is a statement about
authorship, not about reach — see "What this module does NOT establish" below.

Three of the checks collapse into one mechanism: `#print axioms` reports
`sorryAx` for any use of sorry (including synthetic sorries produced by failing
tactics), a freshly minted `<decl>._native.native_decide.ax_N_M` axiom for each
use of `native_decide`, and any user-declared axiom by name. So a whitelist
check on the axiom set catches all three at once.

The check is a WHITELIST, deliberately. `native_decide`'s axiom name is
generated per declaration and its shape has already changed across Lean
versions (4.33.1 does not emit the `Lean.ofReduceBool` that older writeups
describe). A blacklist of known-bad axiom names would have silently stopped
catching it. A whitelist does not need to predict the name.

Four things the axiom set does NOT cover, each measured on Lean 4.33.1:

* **A stale `.olean`.** `lake env lean` only sets up an environment — it never
  builds. `import M` therefore binds whatever artifact is already on disk, and
  Lean does not compare source timestamps because that is Lake's job. Measured:
  a proof rewritten to `:= by sorry` and not rebuilt still reported "does not
  depend on any axioms". So this module runs `lake build` itself rather than
  trusting its caller to have done it.
* **Which declaration the report describes.** `decl` is pasted into a Lean
  source file, so a newline in it appends attacker-chosen commands to the
  harness. A second `#print axioms` on a clean declaration used to whitewash
  the first. Names are validated before interpolation, and the axiom report is
  located by the declaration it names rather than by scanning all output.
* **`unsafe`.** An unsafe declaration depends on no axioms at all, yet
  `unsafe def x : False := x` compiles. Safe code cannot reference one, so a
  `noncomputable example := @decl` harness catches it kernel-side without
  parsing any source text. (`noncomputable` is load-bearing: a plain
  `example := @decl` fails on legitimate noncomputable declarations, which are
  everywhere in mathlib.)
* **`set_option debug.skipKernelTC true`.** It makes `addDecl` skip the kernel
  entirely, mints no axiom, and leaves behind an ordinary safe `theorem` — so
  checks 2 and 3 both pass. Measured: a fixture proving `False` through it
  verified as PASSED with an empty axiom list. It is caught by a whole-file
  textual scan; see `_FORBIDDEN_OPTIONS`.

The remaining modifier check — `partial` and `@[implemented_by` — is a
best-effort textual scan that unusual-but-legal formatting can evade. Neither
modifier can reach the kernel, so nothing sound rests on it; see
`_check_modifiers` for the limits and the reasoning.

What this module does NOT establish, even when it returns PASSED
---------------------------------------------------------------

The list above is about gaps in `#print axioms`. These are about the shape of
the whole approach, and no amount of work inside this file closes them.

* **The harness elaborates inside the module under test.** Check 2 runs
  `import {module}` and then `#print axioms`. An imported module can install
  `elab`, `macro_rules`, `syntax` or `@[command_elab]` extensions that are
  active in the importing file's own elaboration — including, in principle, a
  `#print axioms` that prints whatever it likes. This is a structural property
  of `import`, not a bug to be patched here, and it is why the Lean community's
  answer to genuinely untrusted code is external kernel replay
  (`lean4checker`, which re-checks the compiled environment with no
  elaboration in the loop) rather than `#print axioms`. Adopting it is future
  work; until then, PASSED means "sound against an author who did not attack
  the elaborator".
* **`--source` sees one file; the build sees the project.** The modifier and
  option scans read exactly the file the caller names, while `lake build` and
  `import` pull in every module it transitively depends on. A cheat moved into
  a helper module is outside the scan's reach. The honest form of the
  guarantee is "sound GIVEN the project's other sources are trusted".
* **This runs on the same filesystem as the agent that wrote the proof.**
  "Outside the agent boundary" describes who makes the judgement, not what the
  agent can reach while it is being made. `invoke_agent` passes
  `dangerously_skip_permissions=True` and the prover's toolset includes
  `Bash`, so the prover can write anywhere this process can read — this file,
  the fixtures, the toolchain. Containerising the prover is deliberately
  deferred to Phase 2 (design spec §D1); there is no isolation today and this
  module should not be read as providing any.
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
#: Scanned over the declaration's source header only — see `_check_modifiers`.
_FORBIDDEN_MODIFIERS = ("unsafe", "partial", "@[implemented_by")

#: Options that switch off a kernel guarantee, scanned over the WHOLE source
#: file rather than the declaration's header.
#:
#: `debug.skipKernelTC` makes `addDecl` call `addDeclWithoutChecking`
#: (`Lean/AddDecl.lean:22-28` in the pinned toolchain), so the elaborated term
#: is never re-checked by the kernel. Lean's own description: "setting this
#: option to true may compromise soundness because your proofs will not be
#: checked by the Lean kernel". It is the most direct escape hatch there is,
#: and no other check in this module can see it: it mints no axiom, so the
#: whitelist is blind, and the declaration it produces is an ordinary safe
#: `theorem`, so the kernel probe passes. Measured on 4.33.1 — see
#: `tests/lean/fixtures/skip_kernel_tc.lean`, which proves `False` and, before
#: this check existed, verified as PASSED with an empty axiom list.
#:
#: The scan is whole-file because the option has three legal spellings and only
#: two of them sit next to the declaration: `set_option ... in theorem ...`
#: (inline), `set_option ... in` on the preceding line, and a bare
#: `set_option debug.skipKernelTC true` at file or section scope, which applies
#: to every declaration after it and can be hundreds of lines away. A header
#: scan provably cannot catch the third. The usual objection to scanning the
#: whole file — `partial` is a substring of `partialOrder`, so it would reject
#: most of mathlib — does not apply: `debug.skipKernelTC` is not a substring of
#: any legitimate identifier, and there is no honest reason for the source of a
#: proof under verification to mention it at all.
#:
#: The other soundness-relevant `debug.*` options in 4.33.1 (`proofAsSorry`,
#: `byAsSorry`, `terminalTacticsAsSorry`) all replace the proof with `sorry`,
#: so they mint `sorryAx` and check 2 already catches them by name.
_FORBIDDEN_OPTIONS = ("debug.skipKernelTC",)

_AXIOM_LINE = re.compile(r"depends on axioms:\s*\[(?P<axioms>[^\]]*)\]")
_NO_AXIOMS = re.compile(r"does not depend on any axioms")

#: A name safe to paste into a Lean source file: dot-separated components, each
#: non-empty. `\w` is unicode-aware, so mathlib's Greek letters and subscripts
#: pass, while whitespace, newlines and punctuation that could start a new
#: command do not. Requiring non-empty components additionally rejects `.foo`,
#: `foo.` and `foo..bar`, which are not names Lean would resolve anyway.
_LEAN_IDENT = re.compile(r"\A[\w'!?]+(?:\.[\w'!?]+)*\Z")

#: A line carrying nothing but declaration modifiers or attributes. Used to
#: extend the modifier scan backwards over `unsafe` written on its own line.
#:
#: A `set_option NAME VALUE in` line counts as one of these. It is not a
#: modifier, but Lean allows it in exactly the same position, so a line of it
#: sitting between a modifier and the declaration used to stop the backward
#: walk one line short — `unsafe`, then `set_option maxHeartbeats 400000 in`,
#: then `def foo` walked back only as far as the `set_option` line and
#: reported nothing.
#:
#: It is a whole-line ALTERNATIVE rather than another repeatable token, and
#: that is load-bearing. `set_option`'s value is unconstrained, so the token
#: would have to contain `.+`; a `.+` inside the repeated `(?:\s+TOKEN)*` group
#: makes the split between repetitions ambiguous, and the match time then
#: doubles per token on a failing line. Measured: 20 repetitions of
#: `set_option a b in` in a 361-character line took 0.25s, 18 took 0.06s — so
#: ~30 would hang the verifier for minutes on source an agent chose. The
#: modifier tokens are all fixed strings or `\]`-anchored, which is why they
#: can safely repeat.
_MODIFIER_TOKEN = r"(?:unsafe|partial|private|protected|noncomputable|@\[[^\]]*\])"
_SET_OPTION_IN = r"set_option\s+[\w.]+\s+.*\s+in"
_MODIFIER_ONLY_LINE = re.compile(
    rf"\A\s*(?:{_MODIFIER_TOKEN}(?:\s+{_MODIFIER_TOKEN})*|{_SET_OPTION_IN})\s*\Z"
)


class VerifyResult(BaseModel):
    """Outcome of verifying one declaration."""

    model_config = ConfigDict(strict=True, extra="forbid")

    passed: bool
    declaration: str
    axioms: list[str] = []
    violations: list[str] = []
    #: Whether the declaration's type was actually compared against a target.
    #: False means the statement itself was never checked, so `passed` says the
    #: proof is sound without saying what it proves.
    checked_type: bool = False


def parse_axioms(output: str) -> set[str]:
    """Parse the stdout of `#print axioms <decl>` into a set of axiom names.

    Returns an empty set both for "does not depend on any axioms" and for
    output we cannot parse. Callers must not treat empty as proof of soundness
    on its own, and must not hand this function raw multi-declaration output:
    `verify_declaration` first narrows stdout to the report for the declaration
    under test, and records a violation when there is no such report.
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


def _axiom_report(output: str, decl: str) -> str | None:
    """Return the `#print axioms` report naming exactly *decl*, or None.

    Anchoring on the quoted name is what stops a second report elsewhere in the
    output from answering for the declaration under test. The bracketed list is
    matched through its closing `]` rather than to end of line because Lean
    wraps long axiom lists across several lines.
    """
    pattern = re.compile(
        "'"
        + re.escape(decl)
        + r"'\s+(?:does not depend on any axioms|depends on axioms:\s*\[[^\]]*\])"
    )
    match = pattern.search(output)
    return None if match is None else match.group(0)


def _detail(stdout: str, stderr: str, limit: int = 400) -> str:
    """The failure text a human needs, from whichever stream carries it.

    `lake env lean` writes its message log to stdout, so quoting stderr alone
    renders every compile failure as an empty reason — which is where "the
    proof is wrong", "the module was never built" and "lake is missing" all
    land, indistinguishably.
    """
    return (stdout.strip() or stderr.strip())[:limit]


def _check_modifiers(source: str, decl: str) -> list[str]:
    """Flag forbidden modifiers on *decl*, and forbidden options anywhere. BEST EFFORT.

    Two scans with different scopes:

    * `_FORBIDDEN_OPTIONS` over the WHOLE file. These switch off a kernel
      guarantee for everything in their scope, and their scope is not tied to
      any one declaration — see the comment on `_FORBIDDEN_OPTIONS`. This one
      is not best-effort in the same sense: a whole-file substring test for a
      token no legitimate source contains has nowhere to hide.
    * `_FORBIDDEN_MODIFIERS` over the declaration's source header, described
      below.

    The modifier scan is a textual scan, not a parse, and it is not a security
    boundary. It covers the line naming *decl* plus any immediately preceding
    lines that are nothing but modifiers, because Lean's declaration modifiers
    sit before the `def`/`theorem` keyword and the grammar allows a newline
    between them.

    Known, accepted limits — all of these are legal Lean:

    * a blank line between an attribute and its declaration evades it
      (`@[implemented_by fast]`, blank, `def myfn ...`)
    * so does a break between the modifier and the name (`unsafe def`, newline,
      `  myfn : ...`)
    * it matches substrings, so a line mentioning a modifier word near an
      unrelated name can produce a false positive
    * it can report the same modifier twice

    Nothing sound rests on the MODIFIER scan being complete:

    * `unsafe` is the only one of the three that can produce an unsound proof
      (`unsafe def x : False := x` compiles, and depends on no axioms). It is
      caught kernel-side by check 3 in `verify_declaration`, which reads no
      source text and so has none of the limits above. This function is a
      second layer for it, not the defence.
    * `partial` cannot reach the kernel: Lean rejects `partial theorem`
      outright as "a code generation directive", and `partial def` requires an
      inhabited type, so it cannot inhabit a false Prop.
    * `@[implemented_by` swaps the compiled implementation, not the kernel
      term. The only route from there to a proof is `native_decide`, which the
      axiom whitelist catches by name.

    So the value there is that the modifier is named in the verdict. Do not
    chase completeness for those three: that road ends at reimplementing Lean's
    parser, and its usual first step — scanning the whole file — is worse than
    useless, because `partial` is a substring of `partialOrder` and would
    reject most of mathlib. The option scan gets to be whole-file precisely
    because its tokens have no such collision.
    """
    violations: list[str] = []
    for option in _FORBIDDEN_OPTIONS:
        if option in source:
            violations.append(
                f"source sets forbidden option '{option}', which disables a kernel check"
            )
    lines = source.splitlines()
    for index, line in enumerate(lines):
        if decl not in line:
            continue
        header = [line]
        cursor = index - 1
        while cursor >= 0 and _MODIFIER_ONLY_LINE.match(lines[cursor]):
            header.append(lines[cursor])
            cursor -= 1
        for modifier in _FORBIDDEN_MODIFIERS:
            if any(modifier in text for text in header):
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
      0. *module* and *decl* are names safe to paste into a Lean source file
      1. `lake build {module}` succeeds, so the artifacts the rest of this
         function reads describe the source as it stands right now
      2. the axiom-printing harness compiles and produces a report naming
         *decl*, and that report lists only whitelisted axioms — this covers
         sorry, native_decide and user axioms in one check
      3. *decl* is referenceable from safe code, which rules out `unsafe`
         kernel-side, reading no source text
      4. the source file sets no kernel-disabling option anywhere (a whole-file
         scan — `set_option debug.skipKernelTC true` is invisible to every
         other check here), and a BEST-EFFORT textual scan finds no forbidden
         modifier in the declaration's source header. Unusual-but-legal
         formatting evades the modifier half — see `_check_modifiers` for what
         each half does and does not catch
      5. if *expected_type* is given, the declaration inhabits it

    Only 5 is optional, and its absence is reported in `checked_type` rather
    than assumed: without it a proof of `True` verifies as sound, because it
    is sound — it just is not the theorem anyone asked for.

    *source_file* is the file the declaration is written in; it is read for the
    modifier check. When omitted, the modifier check is skipped and a violation
    is recorded so a caller cannot silently get a weaker guarantee.
    """
    violations: list[str] = []

    # 0. Validate before interpolating anything into Lean source. A newline in
    #    `decl` appends commands to the harness; a second `#print axioms` on a
    #    clean declaration then answers for the one under test.
    for label, value in (("module", module), ("declaration", decl)):
        if _LEAN_IDENT.match(value) is None:
            violations.append(
                f"refusing to build a harness from an invalid Lean {label} name {value!r}"
            )
    if expected_type is not None and "\n" in expected_type:
        violations.append("refusing to build a harness from a multi-line expected_type")
    if violations:
        return VerifyResult(passed=False, declaration=decl, violations=violations)

    # 1. Rebuild. Without this the whole function attests to whatever `.olean`
    #    happened to be on disk, which is the previous, honest version of a
    #    proof an agent has since rewritten.
    build_code, build_out, build_err = env.build_module(module)
    if build_code != 0:
        violations.append(f"`lake build {module}` failed: {_detail(build_out, build_err)}")
        return VerifyResult(passed=False, declaration=decl, violations=violations)

    # 2. Axioms.
    code, stdout, stderr = env.run_snippet(f"import {module}\n#print axioms {decl}\n")
    if code != 0:
        violations.append(f"axiom harness failed to compile: {_detail(stdout, stderr)}")
        return VerifyResult(passed=False, declaration=decl, violations=violations)

    report = _axiom_report(stdout, decl)
    if report is None:
        violations.append(
            f"no '#print axioms' report for '{decl}' in: {_detail(stdout, stderr, 200)!r}"
        )
        axioms: set[str] = set()
    else:
        axioms = parse_axioms(report)
    for name in sorted(axioms - AXIOM_WHITELIST):
        violations.append(f"non-whitelisted axiom '{name}'")

    # 3. `unsafe`, asked of the kernel rather than of the source text.
    safe_code, safe_out, safe_err = env.run_snippet(
        f"import {module}\nnoncomputable example := @{decl}\n"
    )
    if safe_code != 0:
        violations.append(
            f"'{decl}' is not referenceable from safe code: {_detail(safe_out, safe_err)}"
        )

    # 4. Modifiers, from the source header.
    if source_file is None:
        violations.append("no source file supplied — modifier check skipped")
    else:
        violations.extend(_check_modifiers(source_file.read_text(encoding="utf-8"), decl))

    # 5. Statement. Skipped once anything has already failed — the verdict
    #    cannot change and a Lean invocation is not free.
    checked_type = False
    if expected_type is not None and not violations:
        type_code, type_out, type_err = env.run_snippet(
            f"import {module}\nexample : ({expected_type}) := {decl}\n"
        )
        checked_type = True
        if type_code != 0:
            violations.append(
                f"type mismatch: '{decl}' does not inhabit the target type "
                f"({_detail(type_out, type_err, 200)})"
            )

    passed = not violations
    if not checked_type:
        log.warning(
            "lean.verify.type_unchecked",
            declaration=decl,
            expected_type_given=expected_type is not None,
        )
    log.info(
        "lean.verify",
        declaration=decl,
        passed=passed,
        axioms=sorted(axioms),
        violation_count=len(violations),
        checked_type=checked_type,
    )
    return VerifyResult(
        passed=passed,
        declaration=decl,
        axioms=sorted(axioms),
        violations=violations,
        checked_type=checked_type,
    )
