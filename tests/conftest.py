"""Shared pytest fixtures for remote-factory tests."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from factory.models import FactoryConfig

# Disable CEO completion guard by default in tests.
# Tests that need to exercise the guard can unset this or test with mocked invoke_agent.
os.environ["FACTORY_CEO_RESPAWN_DISABLED"] = "1"


@pytest.fixture(autouse=True)
def _no_raw_terminal():
    """Never let a prompt take over the terminal during a test.

    `factory.contained.style.read_key`/`read_line` put stdin into cbreak mode whenever it *is* a
    terminal — and a test run launched from a shell has one. A prompt would then block forever on a
    keypress that is never coming, ignoring any `builtins.input` patch, because the raw path does
    not go through `input()` at all. Forcing the documented fallback makes every prompt
    line-buffered, which is the path the tests patch.
    """
    with patch("factory.contained.style._raw_session", return_value=None):
        yield


@pytest.fixture(autouse=True)
def _isolate_registry(tmp_path: Path) -> None:
    """Redirect global registry to tmp_path during tests to avoid polluting ~/.factory/."""
    os.environ["FACTORY_REGISTRY_DIR"] = str(tmp_path / ".factory-test-registry")
    yield  # type: ignore[misc]
    os.environ.pop("FACTORY_REGISTRY_DIR", None)


@pytest.fixture(autouse=True)
def _reset_agent_failure_counter() -> None:
    """Reset consecutive agent failure counter between tests."""
    import factory.agents.runner as runner_module

    runner_module._consecutive_failures = 0
    yield  # type: ignore[misc]
    runner_module._consecutive_failures = 0


@pytest.fixture(autouse=True)
def _mock_worktree(tmp_path: Path, request: pytest.FixtureRequest) -> None:
    """Stub worktree functions for tests that don't exercise worktree logic.

    Tests in test_worktree.py opt out via the 'real_worktree' marker.
    """
    if "real_worktree" in {m.name for m in request.node.iter_markers()}:
        yield  # type: ignore[misc]
        return

    def _fake_create(
        project_path: Path, base_branch: str = "main", run_id: str | None = None
    ) -> tuple[Path, str]:
        return project_path, "factory/run-fake0000"

    def _fake_remove(project_path: Path, worktree_path: Path, branch: str) -> None:
        pass

    def _fake_prune(project_path: Path) -> list[str]:
        return []

    with (
        patch("factory.worktree.create_worktree", side_effect=_fake_create),
        patch("factory.worktree.remove_worktree", side_effect=_fake_remove),
        patch("factory.worktree.prune_stale", side_effect=_fake_prune),
    ):
        yield  # type: ignore[misc]


@pytest.fixture
def tmp_project(tmp_path: Path) -> Path:
    """Create a minimal project directory with git init."""
    import subprocess

    project = tmp_path / "test-project"
    project.mkdir()
    subprocess.run(["git", "init"], cwd=project, capture_output=True, check=True)
    subprocess.run(
        ["git", "commit", "--allow-empty", "-m", "initial"],
        cwd=project,
        capture_output=True,
        check=True,
        env={
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@test.com",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@test.com",
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin:/usr/local/bin",
        },
    )
    return project


@pytest.fixture
def sample_config() -> FactoryConfig:
    """Return a sample FactoryConfig for testing."""
    return FactoryConfig(
        goal="Build a test project",
        scope=["src/**/*.py", "tests/**/*.py"],
        guards=["Do not delete tests"],
        eval_command="",
        eval_threshold=0.8,
        constraints=["Prefer small changes"],
    )


@pytest.fixture
def python_project(tmp_path: Path) -> Path:
    """Create a minimal Python project with pyproject.toml and tests."""
    project = tmp_path / "my-project"
    project.mkdir()

    (project / "pyproject.toml").write_text(
        '[project]\nname = "my-project"\nversion = "0.1.0"\n'
        'requires-python = ">=3.11"\n'
        'dependencies = ["pydantic>=2.0"]\n\n'
        '[tool.pytest.ini_options]\nasyncio_mode = "auto"\n\n'
        "[tool.ruff]\nline-length = 100\n\n"
        '[dependency-groups]\ndev = ["pytest>=8.0", "ruff>=0.8"]\n'
    )
    (project / "uv.lock").write_text("")
    (project / "my_project").mkdir()
    (project / "my_project" / "__init__.py").write_text("")
    (project / "tests").mkdir()
    (project / "tests" / "__init__.py").write_text("")
    (project / "tests" / "test_basic.py").write_text("def test_ok(): pass\n")
    (project / "README.md").write_text("# My Project\nA CLI tool.\n")

    return project


@pytest.fixture
def obsidian_vault(tmp_path: Path) -> Path:
    """Create a temporary Obsidian vault directory."""
    vault = tmp_path / "vault"
    vault.mkdir()
    return vault


@pytest.fixture(scope="session")
def lean_project() -> Path:
    """A provisioned Lean project for @pytest.mark.slow tests.

    NOT under tmp_path. A mathlib checkout is ~7.6 GB across ~140k files and
    there is no shared mathlib cache on disk — the bytes live inside each
    project's own `.lake`. Provisioning into a per-session temp directory
    would re-download 6.5 GB every time the slow tests run.

    So the project lives at a stable path keyed by the pinned mathlib
    revision: provisioned once, reused forever, and automatically distinct
    when MATHLIB_REV changes. Set FACTORY_LEAN_TEST_ROOT to point CI or a
    developer at a prebuilt one.

    The default location is under `tempfile.gettempdir()`, which is right when
    TMPDIR points at real disk with room to spare, and wrong in two common
    cases: a tmpfs `/tmp` (7.6 GB into RAM) and a `/tmp` that gets swept
    periodically (a silent re-download). Set FACTORY_LEAN_CACHE_DIR to a
    durable local path on any machine where either is true.

    `pytest -v` — the command CLAUDE.md documents as "Full suite" — collects and
    runs this fixture's tests too; there is no default `-m 'not slow'`
    deselection. So a missing `lake`/elan toolchain, or `setup_lean_project`
    failing to provision (no network, broken cache, a hung `lake` step) must
    produce a SKIP rather than an ERROR: that is the difference between a
    harmless zero exit and broken CI on a machine that simply has no Lean
    installed. These are environment problems, not statements about the code
    under test.

    That distinction stops here, though: once provisioning has succeeded,
    `_install_lean_fixtures` installing and building the corpus is a different
    kind of failure (see its docstring) and does NOT skip.
    """
    import shutil
    import subprocess
    import tempfile

    from factory.lean.setup import MATHLIB_REV, setup_lean_project

    # `os` and `Path` are already imported at the top of conftest.py;
    # `shutil`, `subprocess`, and `tempfile` are not, hence the local imports above.

    if shutil.which("lake") is None:
        pytest.skip("`lake` not found on PATH — install elan/Lean to run Lean-backed tests")

    override = os.environ.get("FACTORY_LEAN_TEST_ROOT")
    if override:
        root = Path(override).expanduser().resolve()
        if not (root / "lakefile.toml").is_file():
            pytest.skip(f"FACTORY_LEAN_TEST_ROOT={root} is not a Lake project")
        _install_lean_fixtures(root)
        return root

    base = Path(
        os.environ.get("FACTORY_LEAN_CACHE_DIR")
        or Path(tempfile.gettempdir()) / "factory-lean-test"
    ) / MATHLIB_REV[:12]

    lean_root = base / "lean"
    if not (lean_root / ".lake" / "packages" / "mathlib").is_dir():
        base.mkdir(parents=True, exist_ok=True)
        try:
            lean_root = setup_lean_project(base, run_cache=True)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            # TimeoutExpired is not an OSError subclass — a `lake` step that hangs
            # (a stalled network is the realistic case) needs its own arm here, or it
            # would surface as an ERROR after burning its full per-step timeout instead
            # of the SKIP every other provisioning failure gets.
            pytest.skip(f"Lean project provisioning failed: {exc}")

    _install_lean_fixtures(lean_root)
    return lean_root


def _pending_fixture_imports(existing_index: str, stems: list[str]) -> list[str]:
    """Import lines for *stems* not already present as an exact line in *existing_index*.

    Compares whole stripped lines, not raw substrings. A substring test
    (`f"import FactoryMath.Fixtures.{stem}" not in existing_index`) has a prefix bug: if
    `existing_index` already contains the line `import FactoryMath.Fixtures.sorry_direct`,
    then for `stem="sorry"` the substring `"import FactoryMath.Fixtures.sorry"` IS present
    — inside that longer line — so the check would (wrongly) conclude `sorry`'s import is
    already there and never add it. The fixture it names would then never be built, since
    Lake only builds what `FactoryMath.lean` transitively imports.
    """
    existing_lines = {line.strip() for line in existing_index.splitlines()}
    return [
        f"import FactoryMath.Fixtures.{stem}"
        for stem in stems
        if f"import FactoryMath.Fixtures.{stem}" not in existing_lines
    ]


def _install_lean_fixtures(lean_root: Path) -> None:
    """Copy tests/lean/fixtures/*.lean into the project's module tree.

    Lean module names match file paths exactly, so `foo.lean` installed at
    `<root>/FactoryMath/Fixtures/foo.lean` is the module
    `FactoryMath.Fixtures.foo` — which is what tests import it as.

    Copied unconditionally, including into a reused cached project: the
    mathlib tree is what is expensive to rebuild, the fixtures are six small
    files, and a stale copy of a fixture the tests have since edited is a
    debugging trap nobody enjoys.

    They must also be BUILT. `verify_declaration`'s harness does
    `import <module>`, which resolves against `.olean` files, and Lake's
    default `lean_lib` glob builds only the root module plus whatever it
    transitively imports. So each fixture is added to the root module's import
    list and `lake build` is run. With mathlib already cached this is seconds.

    The resulting project reports sorry warnings on every build. That is
    correct: its purpose is to hold proofs that must be rejected.

    A failed `lake build` here is NOT skipped, unlike `lean_project`'s own
    provisioning failures. By the time this function runs, `lake` is on PATH and
    `setup_lean_project` already succeeded — Lean is present and working. A
    corpus that will not compile at that point is a real defect in the
    repository, not an environment problem, and skipping would make every slow
    trust-root test that depends on this corpus vanish from the run while
    pytest still reports green: the one thing those tests exist to answer
    (does the verifier still reject cheating proofs?) becomes indistinguishable
    from "everything is fine". So this fails loudly instead, with the build
    output attached rather than a bare "build failed" that sends the next
    reader back to reproduce it by hand.
    """
    import shutil
    import subprocess

    src = Path(__file__).parent / "lean" / "fixtures"
    if not src.is_dir():
        return

    dest = lean_root / "FactoryMath" / "Fixtures"
    dest.mkdir(parents=True, exist_ok=True)
    stems: list[str] = []
    for lean_file in sorted(src.glob("*.lean")):
        shutil.copy2(lean_file, dest / lean_file.name)
        stems.append(lean_file.stem)

    index = lean_root / "FactoryMath.lean"
    existing = index.read_text() if index.exists() else ""
    missing = _pending_fixture_imports(existing, stems)
    if missing:
        index.write_text(existing.rstrip("\n") + "\n" + "\n".join(missing) + "\n")

    proc = subprocess.run(
        ["lake", "build"], cwd=lean_root, capture_output=True, text=True, timeout=1800
    )
    if proc.returncode != 0:
        pytest.fail(
            f"lake build failed for the fixture corpus in {lean_root} — this is a defect "
            "in the corpus, not an environment problem, so the run does not skip it:\n"
            f"--- stdout ---\n{proc.stdout.strip()}\n"
            f"--- stderr ---\n{proc.stderr.strip()}"
        )
