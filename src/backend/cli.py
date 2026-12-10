"""The `insureco` command and its subcommands."""

import argparse
import getpass
import sys

from backend.accounts import set_password
from backend.database import database_name, engine
from backend.passwords import check_rule
from backend.seed import SEED_PASSWORD_VARIABLE, reset, seed, seed_passwords


def run_seed(_: argparse.Namespace) -> None:
    """Create the app's tables and insert the seed data that's absent."""
    for table, count in seed(engine()).items():
        print(f"{table}: {count} inserted")
    try:
        count = seed_passwords(engine())
    except ValueError as error:
        sys.exit(f"Passwords not set: {error}")
    if count:
        print(f"Set {count} handlers' passwords from {SEED_PASSWORD_VARIABLE}")


def read_password() -> str:
    """Prompt for a new password twice on a terminal, or read one line from stdin."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("New password: ")
    if getpass.getpass("The same again: ") != first:
        sys.exit("Not set: the two passwords differ.")
    return first


def run_set_password(arguments: argparse.Namespace) -> None:
    """Set a handler's password, so they can sign in."""
    password = read_password()
    try:
        check_rule(password)
    except ValueError as error:
        sys.exit(f"Not set: {error}")
    with engine().begin() as db:
        if not set_password(db, arguments.handler_id, password):
            sys.exit(f"Not set: there's no handler {arguments.handler_id}.")
    print(f"Set the password for {arguments.handler_id}")


def run_reset(arguments: argparse.Namespace) -> None:
    """Drop the app's tables, once the database is named to confirm it."""
    name = database_name()
    if not name:
        sys.exit("Not reset: DATABASE_URL names no database.")
    if arguments.confirm != name:
        sys.exit(
            f"Not reset: this would drop the tables in {name!r}. "
            f"Run `insureco reset --confirm {name}` to go ahead."
        )
    reset(engine())
    print(f"Dropped the app's tables in {name!r}")


def parser() -> argparse.ArgumentParser:
    """Build the command's parser, one subcommand per job."""
    commands = argparse.ArgumentParser(
        prog="insureco", description="InsureCo's claims platform"
    )
    subcommands = commands.add_subparsers(dest="command", required=True)

    seeding = subcommands.add_parser("seed", help=run_seed.__doc__)
    seeding.set_defaults(run=run_seed)

    resetting = subcommands.add_parser("reset", help=run_reset.__doc__)
    resetting.add_argument(
        "--confirm",
        required=True,
        metavar="ENV",
        help="The database to drop: `local`, or the Postgres database's name",
    )
    resetting.set_defaults(run=run_reset)

    passwords = subcommands.add_parser("set-password", help=run_set_password.__doc__)
    passwords.add_argument("handler_id", metavar="HND-xx", help="The handler's id")
    passwords.set_defaults(run=run_set_password)
    return commands


def main(argv: list[str] | None = None) -> None:
    """Run the subcommand named on the command line."""
    arguments = parser().parse_args(argv)
    arguments.run(arguments)
