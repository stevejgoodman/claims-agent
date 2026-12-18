"""The Lambdas' zips: built with npm and uv only, in the repo's layout."""

from pathlib import Path

import aws_cdk as cdk
import bundle
import pytest
from app_stack import HANDLER
from aws_cdk import aws_lambda as lambda_
from bundle import (
    APP_TARGET_ZIP,
    APP_ZIP,
    CONTEXT_ZIP,
    MEMORY_ZIP,
    Bundle,
    BundlingError,
    Zip,
    lambda_code,
)

CONTEXT_FILES = (
    "claim_rules.yaml",
    "claims_manual.md",
    "data_dictionary.yaml",
    "glossary.yaml",
    "plans.yaml",
    "policy_wording.md",
    "reference_data.yaml",
)
REPO_FILES = (
    "src/backend/main.py",
    "src/insureco/__init__.py",
    "src/insureco/names.py",
    "src/insureco/lambda_target.py",
    "src/insureco/connect.py",
    "src/insureco/secret_store.py",
    "src/insureco/cli.py",
    "src/insureco/app_operations.py",
    "src/app_target/__init__.py",
    "src/app_target/lambda_handler.py",
    "src/evals/__init__.py",
    "src/evals/scoring.py",
    "src/evals/metrics.py",
    "src/context_layer/__init__.py",
    "src/context_layer/files.py",
    "src/memory_store/__init__.py",
    "src/memory_store/store.py",
    "src/backend/__pycache__/main.cpython-312.pyc",
    "src/agent/worker.py",
    *(f"context/{name}" for name in CONTEXT_FILES),
    "dashboard/dist/index.html",
    "dashboard/dist/assets/app.js",
    "infra/certs/global-bundle.pem",
    "tests/test_x.py",
    ".env",
)


@pytest.fixture
def repo(tmp_path) -> Path:
    """A fake repo holding every file a zip copies, and others that must stay out."""
    root = tmp_path / "repo"
    for name in REPO_FILES:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(name)
    return root


class Recorder:
    """Records each command; `uv export` writes its requirements file."""

    def __init__(self) -> None:
        self.commands: list[tuple[list[str], Path]] = []

    def __call__(self, command, cwd) -> None:
        self.commands.append((list(command), cwd))
        if command[:2] == ["uv", "export"]:
            Path(command[command.index("--output-file") + 1]).write_text("x==1\n")


def synth_with(local: Bundle) -> None:
    """Synth a stack holding a zip, bundling it as a deploy would."""
    app = cdk.App()
    stack = cdk.Stack(app, "Bundled")
    lambda_.Function(
        stack,
        "Function",
        runtime=bundle.RUNTIME,
        handler=HANDLER,
        code=lambda_code(local),
    )
    app.synth()


@pytest.mark.parametrize(
    ("zip_", "missing"),
    [
        (APP_ZIP, "npm"),
        (APP_ZIP, "uv"),
        (APP_TARGET_ZIP, "uv"),
        (CONTEXT_ZIP, "uv"),
        (MEMORY_ZIP, "uv"),
    ],
)
def test_it_refuses_without_npm_or_uv_rather_than_use_docker(
    repo, monkeypatch, zip_, missing
):
    monkeypatch.setattr(
        bundle.shutil, "which", lambda tool: None if tool == missing else tool
    )
    recorder = Recorder()

    # jsii wraps the BundlingError, so only its message survives.
    with pytest.raises(Exception, match=f"needs {missing}"):
        synth_with(Bundle(zip_, recorder, repo))
    assert recorder.commands == []


def test_only_the_app_needs_npm():
    assert APP_ZIP.tools == ("npm", "uv")
    assert CONTEXT_ZIP.tools == MEMORY_ZIP.tools == ("uv",)


def test_cdk_bundles_the_app_by_building_the_pages_then_installing_arm64_wheels(
    repo, monkeypatch
):
    monkeypatch.setattr(bundle.shutil, "which", lambda tool: tool)
    recorder = Recorder()

    synth_with(Bundle(APP_ZIP, recorder, repo))

    commands = [command for command, _ in recorder.commands]
    assert commands[0] == ["npm", "ci"]
    assert commands[1] == ["npm", "run", "build"]
    assert recorder.commands[0][1] == repo / "dashboard"
    export, install = commands[2], commands[3]
    assert export[:2] == ["uv", "export"]
    assert {"--frozen", "--no-emit-project", "--no-hashes"} <= set(export)
    assert export[export.index("--only-group") + 1] == "server"
    assert install[:3] == ["uv", "pip", "install"]
    platform = install[install.index("--python-platform") + 1]
    assert platform == bundle.PLATFORM == "aarch64-manylinux_2_28"
    assert install[install.index("--python-version") + 1] == "3.12"
    assert install[install.index("--only-binary") + 1] == ":all:"
    target = Path(install[install.index("--target") + 1])
    assert not (target / "requirements.txt").exists()


@pytest.mark.parametrize(
    ("zip_", "group"),
    [(APP_TARGET_ZIP, "app_target"), (CONTEXT_ZIP, "context"), (MEMORY_ZIP, "memory")],
)
def test_a_targets_zip_installs_its_own_group_and_builds_no_pages(
    repo, monkeypatch, zip_, group
):
    monkeypatch.setattr(bundle.shutil, "which", lambda tool: tool)
    recorder = Recorder()

    synth_with(Bundle(zip_, recorder, repo))

    commands = [command for command, _ in recorder.commands]
    assert [command[:2] for command in commands] == [["uv", "export"], ["uv", "pip"]]
    assert commands[0][commands[0].index("--only-group") + 1] == group


def test_it_refuses_a_zip_lambda_cant_unzip(tmp_path, monkeypatch):
    (tmp_path / "big").write_bytes(b"x" * 11)
    monkeypatch.setattr(bundle, "MOST_BYTES", 10)

    with pytest.raises(BundlingError, match="Lambda allows 250 MB"):
        bundle.check_size(tmp_path)


def copied(zip_: Zip, repo: Path, output: Path) -> set[str]:
    bundle.copy_source(output, zip_.copied, repo)
    return {
        str(path.relative_to(output)) for path in output.rglob("*") if path.is_file()
    }


def test_the_app_zip_holds_the_app_in_the_repos_layout_and_nothing_else(repo, tmp_path):
    assert copied(APP_ZIP, repo, tmp_path / "out") == {
        "src/backend/main.py",
        "src/insureco/__init__.py",
        "src/insureco/names.py",
        "src/insureco/lambda_target.py",
        "src/insureco/connect.py",
        "src/insureco/secret_store.py",
        "src/insureco/cli.py",
        "src/insureco/app_operations.py",
        "src/evals/__init__.py",
        "src/evals/scoring.py",
        "context/plans.yaml",
        "context/claims_manual.md",
        "dashboard/dist/index.html",
        "dashboard/dist/assets/app.js",
        "infra/certs/global-bundle.pem",
    }


def test_the_context_zip_holds_the_lookups_and_all_seven_files(repo, tmp_path):
    assert copied(CONTEXT_ZIP, repo, tmp_path / "out") == {
        "src/context_layer/__init__.py",
        "src/context_layer/files.py",
        "src/insureco/__init__.py",
        "src/insureco/names.py",
        "src/insureco/lambda_target.py",
        *(f"context/{name}" for name in CONTEXT_FILES),
    }


def test_the_app_targets_zip_holds_only_the_function_and_what_it_imports(
    repo, tmp_path
):
    assert copied(APP_TARGET_ZIP, repo, tmp_path / "out") == {
        "src/app_target/__init__.py",
        "src/app_target/lambda_handler.py",
        "src/insureco/__init__.py",
        "src/insureco/names.py",
        "src/insureco/lambda_target.py",
        "src/insureco/app_operations.py",
        "src/insureco/secret_store.py",
    }


def test_the_memory_zip_holds_the_store_and_the_ca_bundle(repo, tmp_path):
    assert copied(MEMORY_ZIP, repo, tmp_path / "out") == {
        "src/memory_store/__init__.py",
        "src/memory_store/store.py",
        "src/insureco/__init__.py",
        "src/insureco/names.py",
        "src/insureco/lambda_target.py",
        "src/insureco/connect.py",
        "src/insureco/secret_store.py",
        "infra/certs/global-bundle.pem",
    }


def test_each_zip_in_a_stack_is_bundled_on_its_own(repo, monkeypatch):
    """CDK caches a bundle by its source and options, and the zips all share
    `src`, so without something to tell them apart every function got the first."""
    monkeypatch.setattr(bundle.shutil, "which", lambda tool: tool)
    recorder = Recorder()
    app = cdk.App()
    stack = cdk.Stack(app, "Bundled")
    zips = (("App", APP_TARGET_ZIP), ("Context", CONTEXT_ZIP), ("Memory", MEMORY_ZIP))
    for name, zip_ in zips:
        lambda_.Function(
            stack,
            name,
            runtime=bundle.RUNTIME,
            handler=HANDLER,
            code=lambda_code(Bundle(zip_, recorder, repo)),
        )
    app.synth()

    groups = {arg for command, _ in recorder.commands for arg in command}
    assert {"app_target", "context", "memory"} <= groups
