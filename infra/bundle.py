"""The Lambdas' zips, built on this machine with npm and uv, never in Docker.

Each zip keeps the repo's layout below its root, because our code finds the pages,
the context files and the CA bundle beside it: the wheels at the root, our packages
under ``src/``, which each function puts on ``PYTHONPATH``.
"""

import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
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
# The function puts our packages on its path, beside the runtime's own.
PYTHONPATH = "/var/task/src:/var/runtime"
CA_BUNDLE = "infra/certs/global-bundle.pem"
LEFT_OUT = shutil.ignore_patterns("__pycache__", "*.pyc")

Run = Callable[[Sequence[str], Path], None]


@dataclass(frozen=True)
class Zip:
    """What one function's zip holds: a dependency group's wheels, and our code and
    files, with or without the handler pages built first."""

    group: str
    copied: tuple[str, ...]
    pages: bool = False

    @property
    def tools(self) -> tuple[str, ...]:
        """What building it needs on the PATH."""
        return ("npm", "uv") if self.pages else ("uv",)


APP_ZIP = Zip(
    "server",
    (
        "src/backend",
        "src/insureco",
        "src/evals/__init__.py",
        "src/evals/scoring.py",
        "context/plans.yaml",
        "context/claims_manual.md",
        "dashboard/dist",
        CA_BUNDLE,
    ),
    pages=True,
)
LAMBDA_TARGET_FILES = (
    "src/insureco/__init__.py",
    "src/insureco/names.py",
    "src/insureco/lambda_target.py",
)
APP_TARGET_ZIP = Zip(
    "app_target",
    (
        "src/app_target",
        *LAMBDA_TARGET_FILES,
        "src/insureco/app_operations.py",
        "src/insureco/secret_store.py",
    ),
)
CONTEXT_ZIP = Zip("context", ("src/context_layer", *LAMBDA_TARGET_FILES, "context"))
MEMORY_ZIP = Zip(
    "memory",
    (
        "src/memory_store",
        *LAMBDA_TARGET_FILES,
        "src/insureco/connect.py",
        "src/insureco/secret_store.py",
        CA_BUNDLE,
    ),
)


class BundlingError(Exception):
    """A zip can't be built on this machine."""


def run(command: Sequence[str], cwd: Path) -> None:
    """Run a command, failing the bundle if it fails."""
    subprocess.run(command, cwd=cwd, check=True)  # noqa: S603


def check_tools(tools: Sequence[str]) -> None:
    """Refuse to bundle without the tools, rather than fall back to Docker."""
    missing = [tool for tool in tools if shutil.which(tool) is None]
    if missing:
        raise BundlingError(
            f"Building a Lambda's zip needs {' and '.join(missing)} on the PATH."
        )


def build_dashboard(runner: Run, root: Path = ROOT) -> None:
    """Build the handler pages into dashboard/dist."""
    runner(["npm", "ci"], root / "dashboard")
    runner(["npm", "run", "build"], root / "dashboard")


def install_wheels(output: Path, group: str, runner: Run, root: Path = ROOT) -> None:
    """Install a group's locked wheels for Lambda's arm64 Python."""
    requirements = output / "requirements.txt"
    runner(
        [
            "uv", "export", "--frozen", "--only-group", group, "--no-emit-project",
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


def copy_source(output: Path, copied: Sequence[str], root: Path = ROOT) -> None:
    """Copy our code and the files it reads into the zip, in the repo's layout."""
    for name in copied:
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
            f"The zip is {size // 2**20} MB unzipped; Lambda allows 250 MB."
        )


@jsii.implements(cdk.ILocalBundling)
class Bundle:
    """CDK's local bundling for one function's zip."""

    def __init__(self, zip_: Zip, runner: Run = run, root: Path = ROOT) -> None:
        self.zip, self.runner, self.root = zip_, runner, root

    def try_bundle(self, output_dir: str, options: cdk.BundlingOptions) -> bool:
        output = Path(output_dir)
        check_tools(self.zip.tools)
        if self.zip.pages:
            build_dashboard(self.runner, self.root)
        install_wheels(output, self.zip.group, self.runner, self.root)
        copy_source(output, self.zip.copied, self.root)
        check_size(output)
        return True


def lambda_code(bundle: Bundle) -> lambda_.Code:
    """A zip as a Lambda asset, hashed by its contents, since the pages and the
    context files go in it as well as the code. The bundle reads the repo itself,
    so the asset's source path only has to exist."""
    return lambda_.Code.from_asset(
        str(ROOT / "src"),
        asset_hash_type=cdk.AssetHashType.OUTPUT,
        # CDK requires an image; local bundling always handles the asset.
        bundling=cdk.BundlingOptions(
            image=RUNTIME.bundling_image,
            # CDK reuses a bundle whose source and options match, and every zip
            # shares `src`: naming the zip here keeps them apart.
            environment={"INSURECO_ZIP": bundle.zip.group},
            # jsii.implements makes it an ILocalBundling, which ty can't see.
            local=bundle,  # ty: ignore[invalid-argument-type]
        ),
    )
