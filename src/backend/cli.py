"""The `insureco` command and its subcommands."""

import argparse
import getpass
import sys

from botocore.exceptions import BotoCoreError, ClientError

from backend.accounts import set_password
from backend.database import DATABASE_URL, database_name, database_url, engine_for
from backend.passwords import check_rule
from backend.seed import SEED_PASSWORD_VARIABLE, reset, seed, seed_passwords
from insureco.connect import with_ca_bundle
from insureco.names import APP, database_secret
from insureco.secret_store import EmptySecret, SecretsManager, required

ENV_HELP = "Work on a deployed environment's database, such as dev, not DATABASE_URL"


def app_database_url(arguments: argparse.Namespace) -> str | None:
    """The deployed environment's database as `insureco_app` when --env names one,
    else DATABASE_URL's, else none for the local SQLite file."""
    if not arguments.env:
        return database_url()
    name = database_secret(arguments.env, APP)
    try:
        url = required(SecretsManager(), name)
    except EmptySecret as error:
        sys.exit(f"Not run: {error} Run `insureco db-init` first.")
    except (BotoCoreError, ClientError) as error:
        sys.exit(f"Not run: can't read {name} ({error}).")
    return with_ca_bundle(url)


def run_seed(arguments: argparse.Namespace) -> None:
    """Create the app's tables and insert the seed data that's absent."""
    app_engine = engine_for(app_database_url(arguments))
    for table, count in seed(app_engine).items():
        print(f"{table}: {count} inserted")
    try:
        count = seed_passwords(app_engine)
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
    with engine_for(app_database_url(arguments)).begin() as db:
        if not set_password(db, arguments.handler_id, password):
            sys.exit(f"Not set: there's no handler {arguments.handler_id}.")
    print(f"Set the password for {arguments.handler_id}")


def run_reset(arguments: argparse.Namespace) -> None:
    """Drop the app's tables, once the database is named to confirm it."""
    url = app_database_url(arguments)
    name = database_name(url)
    if not name:
        source = database_secret(arguments.env, APP) if arguments.env else DATABASE_URL
        sys.exit(f"Not reset: {source} names no database.")
    if arguments.confirm != name:
        env = f" --env {arguments.env}" if arguments.env else ""
        sys.exit(
            f"Not reset: this would drop the tables in {name!r}. "
            f"Run `insureco reset --confirm {name}{env}` to go ahead."
        )
    reset(engine_for(url))
    print(f"Dropped the app's tables in {name!r}")


def add_commands(subcommands: argparse._SubParsersAction) -> None:
    """Add the app's subcommands to a parser."""
    seeding = subcommands.add_parser("seed", help=run_seed.__doc__)
    seeding.add_argument("--env", help=ENV_HELP)
    seeding.set_defaults(run=run_seed)

    passwords = subcommands.add_parser("set-password", help=run_set_password.__doc__)
    passwords.add_argument("handler_id", metavar="HND-xx", help="The handler's id")
    passwords.add_argument("--env", help=ENV_HELP)
    passwords.set_defaults(run=run_set_password)
