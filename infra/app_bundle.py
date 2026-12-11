"""The app's zip, built on this machine with npm and uv, never in Docker.

The zip keeps the repo's layout below its root, because the app finds the pages,
the context files and the CA bundle beside its own code: the wheels at the root,
our packages under ``src/``, which the function puts on ``PYTHONPATH``.
"""

import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import aws_cdk as cdk
import jsii
from aws_cdk import aws_lambda as lambda_

ROOT = Path(__file__).resolve().parents[1]
# Lambda's python3.12 runs on Amazon Linux 2023 (glibc 2.34); 2.28 is the oldest
# glibc that argon2-cffi-bindings has an arm64 wheel for.
PLATFORM = "aarch64-manylinux_2_28"
RUNTIME = lambda_.Runtime.PYTHON_3_12
PYTHON_VERSION = RUNTIME.name.removeprefix("python")
# Lambda unzips at most 250 MB; failing here says why before a deploy does.
MOST_BYTES = 240 * 1024 * 1024
TOOLS = ("npm", "uv")
COPIED = (
    "src/backend",
    "src/insureco",
    "src/evals/__init__.py",
    "src/evals/scoring.py",
    "context/plans.yaml",
    "context/claims_manual.md",
    "dashboard/dist",
    "infra/certs/global-bundle.pem",
)
LEFT_OUT = shutil.ignore_patterns("__pycache__", "*.pyc")

Run = Callable[[Sequence[str], Path], None]


class BundlingError(Exception):
    """The app's zip can't be built on this machine."""


def run(command: Sequence[str], cwd: Path) -> None:
    """Run a command, failing the bundle if it fails."""
    subprocess.run(command, cwd=cwd, check=True)  # noqa: S603


def check_tools() -> None:
    """Refuse to bundle without npm and uv, rather than fall back to Docker."""
    missing = [tool for tool in TOOLS if shutil.which(tool) is None]
    if missing:
        raise BundlingError(
            f"Building the app's zip needs {' and '.join(missing)} on the PATH."
        )


def build_dashboard(runner: Run, root: Path = ROOT) -> None:
    """Build the handler pages into dashboard/dist."""
    runner(["npm", "ci"], root / "dashboard")
    runner(["npm", "run", "build"], root / "dashboard")


def install_wheels(output: Path, runner: Run, root: Path = ROOT) -> None:
    """Install the server group's locked wheels for Lambda's arm64 Python."""
    requirements = output / "requirements.txt"
    runner(
        [
            "uv", "export", "--frozen", "--only-group", "server", "--no-emit-project",
            "--no-hashes", "--format", "requirements.txt", "--output-file",
            str(requirements),
        ],
        root,
    )  # fmt: skip
    runner(
        [
            "uv", "pip", "install", "--target", str(output), "--requirements",
            str(requirements), "--python-platform", PLATFORM, "--python-version",
            PYTHON_VERSION, "--only-binary", ":all:",
        ],
        root,
    )  # fmt: skip
    requirements.unlink()


def copy_source(output: Path, root: Path = ROOT) -> None:
    """Copy our code and the files it reads into the zip, in the repo's layout."""
    for name in COPIED:
        source, target = root / name, output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=LEFT_OUT)
        else:
            shutil.copy2(source, target)


def check_size(output: Path) -> None:
    """Refuse a zip too big for Lambda to unzip."""
    size = sum(path.stat().st_size for path in output.rglob("*") if path.is_file())
    if size > MOST_BYTES:
        raise BundlingError(
            f"The app's zip is {size // 2**20} MB unzipped; Lambda allows 250 MB."
        )


@jsii.implements(cdk.ILocalBundling)
class AppBundle:
    """CDK's local bundling for the app's zip."""

    def __init__(self, runner: Run = run, root: Path = ROOT) -> None:
        self.runner, self.root = runner, root

    def try_bundle(self, output_dir: str, options: cdk.BundlingOptions) -> bool:
        check_tools()
        build_dashboard(self.runner, self.root)
        install_wheels(Path(output_dir), self.runner, self.root)
        copy_source(Path(output_dir), self.root)
        check_size(Path(output_dir))
        return True


def app_code(bundle: AppBundle | None = None) -> lambda_.Code:
    """The app's zip as a Lambda asset, hashed by its contents, since the pages and
    the context files go in it as well as the code. The bundle reads the repo
    itself, so the asset's source path only has to exist."""
    return lambda_.Code.from_asset(
        str(ROOT / "src"),
        asset_hash_type=cdk.AssetHashType.OUTPUT,
        # CDK requires an image; local bundling always handles the asset.
        bundling=cdk.BundlingOptions(
            image=RUNTIME.bundling_image,
            # jsii.implements makes it an ILocalBundling, which ty can't see.
            local=bundle or AppBundle(),  # ty: ignore[invalid-argument-type]
        ),
    )
