"""Importing a Lambda's handler with only what its zip holds."""

import subprocess
import sys

PROGRAM = """
import sys

BLOCKED = {blocked!r}

class Refuse:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in BLOCKED or name in BLOCKED:
            raise ImportError(f"{{name}} isn't in the zip")

sys.meta_path.insert(0, Refuse())
import {module}
"""


def imports_without(module: str, blocked: tuple[str, ...]) -> str:
    """Import a module with some packages refused, and return any error."""
    imported = subprocess.run(  # noqa: S603
        [sys.executable, "-c", PROGRAM.format(blocked=blocked, module=module)],
        capture_output=True,
        text=True,
        check=False,
    )
    return imported.stderr if imported.returncode else ""
