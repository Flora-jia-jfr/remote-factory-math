"""`factory lean` — deterministic Lean tooling exposed to the workflow graph.

These commands are the bodies of FnNode / GateNode. They print JSON on request
and use exit codes that a GateNode can read directly: 0 = pass, 1 = fail.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from factory.lean.checker import check_file
from factory.lean.env import LeanEnv, find_lean_root
from factory.lean.verifier import verify_declaration


def _resolve_env(project: str | None, near: Path) -> LeanEnv:
    """Resolve a LeanEnv from an explicit --project or by walking up from *near*.

    An explicit --project is still walked upward: pointing at a subdirectory of
    a Lake project is the common mistake, and silently failing on it is worse
    than quietly doing the right thing.
    """
    start = Path(project).expanduser().resolve() if project else near
    root = find_lean_root(start)
    if root is None:
        raise SystemExit(f"no Lake project found at or above {start}")
    return LeanEnv(root)


def _cmd_check(args: argparse.Namespace) -> int:
    file = Path(args.file).expanduser().resolve()
    env = _resolve_env(args.project, file.parent)
    result = check_file(env, file)
    if args.json:
        print(json.dumps(result.model_dump(), indent=2))
    else:
        for err in result.errors:
            print(f"error: {err}", file=sys.stderr)
        for warn in result.warnings:
            print(f"warning: {warn}")
        print("OK" if result.ok else "FAILED")
    return 0 if result.ok else 1


def _cmd_verify(args: argparse.Namespace) -> int:
    env = _resolve_env(args.project, Path.cwd())
    source = Path(args.source).expanduser().resolve() if args.source else None
    result = verify_declaration(
        env,
        args.module,
        args.declaration,
        expected_type=args.expected_type,
        source_file=source,
    )
    if args.json:
        print(json.dumps(result.model_dump(), indent=2))
    else:
        print(f"declaration: {result.declaration}")
        print(f"axioms:      {', '.join(result.axioms) or '(none)'}")
        # The whole point of checked_type is that a caller can see when the
        # statement itself was never compared against a target. Printing it
        # only in --json would put the silence straight back.
        if not result.checked_type:
            print("statement:   NOT CHECKED (no --expected-type given)")
        for v in result.violations:
            print(f"violation:   {v}", file=sys.stderr)
        print("VERIFIED" if result.passed else "REJECTED")
    return 0 if result.passed else 1


def _cmd_setup(args: argparse.Namespace) -> int:
    from factory.lean.setup import setup_lean_project

    root = setup_lean_project(
        Path(args.path).expanduser().resolve(), run_cache=not args.no_cache
    )
    print(f"Lean project ready at {root}")
    return 0


def cmd_lean(args: argparse.Namespace) -> int:
    """Dispatch a `factory lean` subcommand."""
    handlers = {"check": _cmd_check, "verify": _cmd_verify, "setup": _cmd_setup}
    handler = handlers.get(args.lean_command)
    if handler is None:
        print("usage: factory lean {check,verify,setup} ...", file=sys.stderr)
        return 1
    return handler(args)


def add_lean_parser(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    """Register the `lean` subcommand group."""
    lean_parser = sub.add_parser("lean", help="Lean 4 tooling (check, verify, setup)")
    lean_sub = lean_parser.add_subparsers(dest="lean_command")

    p = lean_sub.add_parser("check", help="Compile a Lean file and report diagnostics")
    p.add_argument("file", help="Path to the .lean file")
    p.add_argument("--project", default=None, help="Lake project root (default: walk upward)")
    p.add_argument("--json", action="store_true", default=False, help="Output as JSON")

    p = lean_sub.add_parser(
        "verify", help="Verify a declaration is a sound proof (the trust root)"
    )
    p.add_argument("module", help="Lean module containing the declaration")
    p.add_argument("declaration", help="Declaration name to verify")
    p.add_argument("--project", default=None, help="Lake project root")
    p.add_argument("--source", default=None, help="Source file, for the modifier check")
    p.add_argument(
        "--expected-type", default=None, help="Target statement the declaration must inhabit"
    )
    p.add_argument("--json", action="store_true", default=False, help="Output as JSON")

    p = lean_sub.add_parser("setup", help="Bootstrap a pinned Lean + Mathlib project")
    p.add_argument("path", help="Project path to provision")
    p.add_argument(
        "--no-cache", action="store_true", default=False,
        help="Skip lake update / cache get / build (scaffold only)",
    )
