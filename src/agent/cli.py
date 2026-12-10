"""The agent's subcommands."""

import argparse

from agent import persistence


def run_reset_agent(_: argparse.Namespace) -> None:
    """Clear the agent's checkpoints and memory."""
    print(persistence.clear())


def add_commands(subcommands: argparse._SubParsersAction) -> None:
    """Add the agent's subcommands to a parser."""
