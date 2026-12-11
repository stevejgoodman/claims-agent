"""The `insureco` command: the app's subcommands and the agent's, in one parser."""

import argparse
import os
import sys

from agent.cli import add_commands as add_agent_commands
from agent.cli import run_reset_agent
from backend.cli import add_commands as add_app_commands
from backend.cli import run_reset
from insureco.db_init import DbInitError, run_db_init
from insureco.secret_store import SecretsManager


def run_reset_either(arguments: argparse.Namespace) -> None:
    """Drop the app's tables with --confirm, or clear the agent's checkpoints and
    memory with --agent, never both."""
    if arguments.agent == (arguments.confirm is not None):
        sys.exit("Not reset: give either --confirm <env> or --agent.")
    if arguments.agent:
        run_reset_agent(arguments)
    else:
        run_reset(arguments)


def run_db_init_command(arguments: argparse.Namespace) -> None:
    """Set up the cluster's extension, schemas and roles, and fill their secrets."""
    admin_url = os.environ.get("ADMIN_DATABASE_URL")
    if not admin_url:
        sys.exit(
            "Not run: set ADMIN_DATABASE_URL in the shell (not in .env) "
            "to the master user's URL."
        )
    try:
        result = run_db_init(
            admin_url, SecretsManager(), arguments.env, rotate=arguments.rotate
        )
    except DbInitError as error:
        sys.exit(f"Not run: {error}")
    for line in result.changes or ["Nothing changed."]:
        print(line.capitalize() if result.changes else line)
    for note in result.notes:
        print(f"Note: {note}")


def parser() -> argparse.ArgumentParser:
    """Build the command's parser, one subcommand per job."""
    commands = argparse.ArgumentParser(
        prog="insureco", description="InsureCo's claims platform"
    )
    subcommands = commands.add_subparsers(dest="command", required=True)
    add_app_commands(subcommands)
    add_agent_commands(subcommands)
    resetting = subcommands.add_parser("reset", help=run_reset_either.__doc__)
    resetting.add_argument(
        "--confirm",
        metavar="ENV",
        help="The app's database to drop: `local`, or the Postgres database's name",
    )
    resetting.add_argument(
        "--agent", action="store_true", help="Clear the agent's checkpoints and memory"
    )
    resetting.set_defaults(run=run_reset_either)
    db_init = subcommands.add_parser("db-init", help=run_db_init_command.__doc__)
    db_init.add_argument("--env", default="dev", help="The environment (default dev)")
    db_init.add_argument(
        "--rotate",
        action="store_true",
        help="Give every role a new password and rewrite its secret",
    )
    db_init.set_defaults(run=run_db_init_command)
    return commands


def main(argv: list[str] | None = None) -> None:
    """Run the subcommand named on the command line."""
    arguments = parser().parse_args(argv)
    arguments.run(arguments)
