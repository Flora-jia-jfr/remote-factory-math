"""Tests for the `factory lean` CLI surface."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.cli import build_parser


class TestLeanParser:
    def test_lean_command_is_registered(self) -> None:
        args = build_parser().parse_args(["lean", "check", "foo.lean"])
        assert args.command == "lean"
        assert args.lean_command == "check"
        assert args.file == "foo.lean"

    def test_verify_takes_module_and_decl(self) -> None:
        args = build_parser().parse_args(
            ["lean", "verify", "My.Module", "my_thm", "--project", "/tmp/p"]
        )
        assert args.lean_command == "verify"
        assert args.module == "My.Module"
        assert args.declaration == "my_thm"
        assert args.project == "/tmp/p"

    def test_verify_accepts_expected_type(self) -> None:
        args = build_parser().parse_args(
            ["lean", "verify", "M", "d", "--expected-type", "1 + 1 = 2"]
        )
        assert args.expected_type == "1 + 1 = 2"

    def test_setup_command_exists(self) -> None:
        args = build_parser().parse_args(["lean", "setup", "/tmp/p"])
        assert args.lean_command == "setup"

    def test_json_flag_on_check(self) -> None:
        args = build_parser().parse_args(["lean", "check", "foo.lean", "--json"])
        assert args.json is True


class TestLeanHandlerRegistered:
    def test_handler_dict_has_lean(self) -> None:
        import factory.cli as cli

        assert hasattr(cli, "cmd_lean")

    def test_check_dispatch_exits_nonzero_with_no_lake_project(
        self, tmp_path: Path
    ) -> None:
        """Traverses the real dispatch: main() -> handlers["lean"] -> cmd_lean ->
        _cmd_check -> _resolve_env, rather than asserting the wiring by inspection.

        A typo in the handlers dict's "lean" key would pass every other test here
        (the export-side `hasattr` check above would still be true) while
        `factory lean check ...` failed at runtime with "Unknown command: lean" —
        that failure mode returns an int 1 rather than raising, so it would NOT
        raise SystemExit here and this test would catch the regression.

        tmp_path guarantees no stray Lake project is found by the upward walk.
        """
        from factory.cli._main import main

        missing = tmp_path / "foo.lean"
        with pytest.raises(SystemExit) as exc_info:
            main(["lean", "check", str(missing)])
        assert exc_info.value.code
        assert "no Lake project found" in str(exc_info.value.code)
