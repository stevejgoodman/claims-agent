"""The `insureco` command: the app's subcommands and the agent's, in one parser."""

import argparse
import sys

from agent.cli import add_commands as add_agent_commands
from agent.cli import run_reset_agent
from backend.cli import add_commands as add_app_commands
from backend.cli import run_reset


def run_reset_either(arguments: argparse.Namespace) -> None:
    """Drop the app's tables with --confirm, or clear the agent's checkpoints and
    memory with --agent, never both."""
    if arguments.agent == (arguments.confirm is not None):
        sys.exit("Not reset: give either --confirm <env> or --agent.")
    if arguments.agent:
        run_reset_agent(arguments)
    else:
        run_reset(arguments)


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
    return commands


def main(argv: list[str] | None = None) -> None:
    """Run the subcommand named on the command line."""
    arguments = parser().parse_args(argv)
    arguments.run(arguments)
