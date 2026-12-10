"""The agent's subcommands."""

import argparse


def run_reset_agent(_: argparse.Namespace) -> None:
    """Clear the agent's checkpoints and memory."""


def add_commands(subcommands: argparse._SubParsersAction) -> None:
    """Add the agent's subcommands to a parser."""
