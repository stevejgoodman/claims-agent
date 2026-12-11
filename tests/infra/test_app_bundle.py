"""The app's zip: built with npm and uv only, in the repo's layout."""

from pathlib import Path

import app_bundle
import aws_cdk as cdk
import pytest
from app_bundle import AppBundle, BundlingError, app_code
from app_stack import HANDLER
from aws_cdk import aws_lambda as lambda_

EXTRAS = (
    "src/evals/metrics.py",
    "src/backend/__pycache__/main.cpython-312.pyc",
    "src/agent/worker.py",
    "context/policy_wording.md",
    "tests/test_x.py",
    ".env",
)


@pytest.fixture
def repo(tmp_path) -> Path:
    """A fake repo holding every copied file, and others that must stay out."""
    root = tmp_path / "repo"
    files = [
        "src/backend/main.py",
        "src/insureco/connect.py",
        "src/evals/__init__.py",
        "src/evals/scoring.py",
        "context/plans.yaml",
        "context/claims_manual.md",
        "dashboard/dist/index.html",
        "dashboard/dist/assets/app.js",
        "infra/certs/global-bundle.pem",
        *EXTRAS,
    ]
    for name in files:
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


def synth_with(bundle: AppBundle) -> None:
    """Synth a stack holding the app's code, bundling it as a deploy would."""
    app = cdk.App()
    stack = cdk.Stack(app, "Bundled")
    lambda_.Function(
        stack,
        "App",
        runtime=app_bundle.RUNTIME,
        handler=HANDLER,
        code=app_code(bundle),
    )
    app.synth()


@pytest.mark.parametrize("missing", ["npm", "uv"])
def test_it_refuses_without_npm_or_uv_rather_than_use_docker(
    repo, monkeypatch, missing
):
    monkeypatch.setattr(
        app_bundle.shutil, "which", lambda tool: None if tool == missing else tool
    )
    recorder = Recorder()

    # jsii wraps the BundlingError, so only its message survives.
    with pytest.raises(Exception, match=f"needs {missing}"):
        synth_with(AppBundle(recorder, repo))
    assert recorder.commands == []


def test_cdk_bundles_by_building_the_pages_then_installing_arm64_wheels(
    repo, monkeypatch
):
    monkeypatch.setattr(app_bundle.shutil, "which", lambda tool: tool)
    recorder = Recorder()

    synth_with(AppBundle(recorder, repo))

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
    assert platform == app_bundle.PLATFORM == "aarch64-manylinux_2_28"
    assert install[install.index("--python-version") + 1] == "3.12"
    assert install[install.index("--only-binary") + 1] == ":all:"
    target = Path(install[install.index("--target") + 1])
    assert not (target / "requirements.txt").exists()


def test_it_refuses_a_zip_lambda_cant_unzip(tmp_path, monkeypatch):
    (tmp_path / "big").write_bytes(b"x" * 11)
    monkeypatch.setattr(app_bundle, "MOST_BYTES", 10)

    with pytest.raises(BundlingError, match="Lambda allows 250 MB"):
        app_bundle.check_size(tmp_path)


def test_it_copies_the_app_in_the_repos_layout_and_nothing_else(repo, tmp_path):
    output = tmp_path / "out"

    app_bundle.copy_source(output, repo)

    copied = {
        str(path.relative_to(output)) for path in output.rglob("*") if path.is_file()
    }
    assert copied == {
        "src/backend/main.py",
        "src/insureco/connect.py",
        "src/evals/__init__.py",
        "src/evals/scoring.py",
        "context/plans.yaml",
        "context/claims_manual.md",
        "dashboard/dist/index.html",
        "dashboard/dist/assets/app.js",
        "infra/certs/global-bundle.pem",
    }
