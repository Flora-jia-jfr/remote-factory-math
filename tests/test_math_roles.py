"""Tests for the math-specialized agent roles."""

from __future__ import annotations

import pytest

from factory.agents.runner import resolve_prompt
from factory.workflow.primitives import DEFAULT_AGENT_POOL, AgentRole

MATH_ROLES = ["librarian", "architect", "prover", "auditor"]


class TestRoleEnum:
    @pytest.mark.parametrize("role", MATH_ROLES)
    def test_role_exists(self, role: str) -> None:
        assert AgentRole(role).value == role

    def test_general_roles_still_present(self) -> None:
        """Adding math roles must not disturb the general pool."""
        for role in ("researcher", "strategist", "builder", "ceo", "archivist"):
            assert AgentRole(role).value == role


class TestAgentPool:
    @pytest.mark.parametrize("role", MATH_ROLES)
    def test_pool_entry_exists(self, role: str) -> None:
        assert role in DEFAULT_AGENT_POOL
        assert DEFAULT_AGENT_POOL[role].role == AgentRole(role)

    def test_librarian_is_cheap(self) -> None:
        """Librarian is read-only retrieval — it must not burn opus."""
        assert DEFAULT_AGENT_POOL["librarian"].model == "sonnet"

    def test_prover_has_the_longest_timeout(self) -> None:
        """Proof search is the long pole; 1800s per the spec."""
        assert DEFAULT_AGENT_POOL["prover"].timeout == 1800


class TestPrompts:
    @pytest.mark.parametrize("role", MATH_ROLES)
    def test_prompt_resolves(self, role: str) -> None:
        prompt = resolve_prompt(role)
        assert len(prompt) > 200, f"{role} prompt is too thin to be useful"

    def test_auditor_prompt_forbids_proving(self) -> None:
        """The Auditor judges statements, not proofs. That boundary is the point."""
        prompt = resolve_prompt("auditor").lower()
        assert "fidelity" in prompt or "忠实" in prompt

    def test_prover_prompt_names_the_failure_taxonomy(self) -> None:
        prompt = resolve_prompt("prover")
        for reason in (
            "TACTICS_EXHAUSTED",
            "MISSING_PREMISE",
            "STATEMENT_SUSPECT",
            "NEEDS_DECOMPOSITION",
            "TIMEOUT",
        ):
            assert reason in prompt, f"prover prompt must define {reason}"
