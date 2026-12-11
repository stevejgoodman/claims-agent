"""The `insureco` command: the app's subcommands and the agent's, in one parser."""

import argparse
import os
import sys
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError

from agent import settings
from agent.cli import add_commands as add_agent_commands
from agent.cli import run_reset_agent
from backend.cli import ENV_HELP, run_reset
from backend.cli import add_commands as add_app_commands
from insureco.db_init import DbInitError, run_db_init
from insureco.deployed import CloudFormation
from insureco.env_file import remove_keys, set_values, value_of
from insureco.environments import LOCAL_KEY, PULLED, NotDeployed, settings_for
from insureco.secret_store import EmptySecret, SecretsManager

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def run_reset_either(arguments: argparse.Namespace) -> None:
    """Drop the app's tables with --confirm, or clear the agent's checkpoints and
    memory with --agent, never both."""
    if arguments.agent == (arguments.confirm is not None):
        sys.exit("Not reset: give either --confirm <env> or --agent.")
    if arguments.agent and arguments.env:
        sys.exit(
            "Not reset: --env works with --confirm only. To clear a deployed "
            "agent's work, run `insureco env pull --env <env>`, then reset --agent."
        )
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


def run_env_pull(arguments: argparse.Namespace) -> None:
    """Write a deployed environment's settings into .env, so the worker works
    against the deployed app and keeps its checkpoints and memory on Aurora."""
    try:
        values = settings_for(arguments.env, SecretsManager(), CloudFormation())
    except (NotDeployed, EmptySecret, BotoCoreError, ClientError) as error:
        sys.exit(f"Not pulled: {error}")
    text = ENV_FILE.read_text() if ENV_FILE.exists() else ""
    ENV_FILE.write_text(set_values(text, values))
    ENV_FILE.chmod(0o600)  # it now holds a database password and the agent key
    print(f"Wrote {', '.join(values)} for {arguments.env} into {ENV_FILE.name}")


def run_env_clear(_: argparse.Namespace) -> None:
    """Remove the deployed settings from .env, so everything runs locally again:
    the worker's key goes back to the local app's direct key, when .env has one."""
    if not ENV_FILE.exists():
        return
    text = remove_keys(ENV_FILE.read_text(), PULLED)
    local_key = value_of(text, LOCAL_KEY)
    if local_key:
        text = set_values(text, {settings.API_KEY: local_key})
    ENV_FILE.write_text(text)
    print(f"Removed {', '.join(PULLED)} from {ENV_FILE.name}")
    if local_key:
        print(f"Set {settings.API_KEY} to {LOCAL_KEY}'s value, for the local app")


def add_env_commands(subcommands: argparse._SubParsersAction) -> None:
    """Add `env pull` and `env clear`."""
    env = subcommands.add_parser("env", help="Switch .env between deployed and local")
    actions = env.add_subparsers(dest="action", required=True)
    pull = actions.add_parser("pull", help=run_env_pull.__doc__)
    pull.add_argument("--env", required=True, help="The environment, such as dev")
    pull.set_defaults(run=run_env_pull)
    clear = actions.add_parser("clear", help=run_env_clear.__doc__)
    clear.set_defaults(run=run_env_clear)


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
    resetting.add_argument("--env", help=ENV_HELP)
    resetting.set_defaults(run=run_reset_either)
    db_init = subcommands.add_parser("db-init", help=run_db_init_command.__doc__)
    db_init.add_argument("--env", default="dev", help="The environment (default dev)")
    db_init.add_argument(
        "--rotate",
        action="store_true",
        help="Give every role a new password and rewrite its secret",
    )
    db_init.set_defaults(run=run_db_init_command)
    add_env_commands(subcommands)
    return commands


def main(argv: list[str] | None = None) -> None:
    """Run the subcommand named on the command line."""
    arguments = parser().parse_args(argv)
    arguments.run(arguments)
