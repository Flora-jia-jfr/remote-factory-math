"""Tests for the `factory lean` CLI surface."""

from __future__ import annotations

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
