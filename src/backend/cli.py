"""The `insureco` command and its subcommands."""

import argparse


def parser() -> argparse.ArgumentParser:
    """Build the command's parser, one subcommand per job."""
    commands = argparse.ArgumentParser(
        prog="insureco", description="InsureCo's claims platform"
    )
    commands.add_subparsers(dest="command", required=True)
    return commands


def main(argv: list[str] | None = None) -> None:
    """Run the subcommand named on the command line."""
    parser().parse_args(argv)
