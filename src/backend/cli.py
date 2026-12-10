"""The `insureco` command and its subcommands."""

import argparse
import sys

from backend.database import database_name, engine
from backend.seed import reset, seed


def run_seed(_: argparse.Namespace) -> None:
    """Create the app's tables and insert the seed data that's absent."""
    for table, count in seed(engine()).items():
        print(f"{table}: {count} inserted")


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
    return commands


def main(argv: list[str] | None = None) -> None:
    """Run the subcommand named on the command line."""
    arguments = parser().parse_args(argv)
    arguments.run(arguments)
