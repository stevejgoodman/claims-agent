"""The agent's subcommands."""

import argparse
import logging

from agent import persistence
from agent.app import App
from agent.persistence import persistence as keep
from agent.worker import Worker, make_harness


def run_worker(_: argparse.Namespace) -> None:
    """Start the agent worker, which takes runs from the app and works them."""
    logging.basicConfig(level=logging.INFO)
    app = App()
    with keep() as kept:
        worker = Worker(app, make_harness(app, kept))
        worker.stop_on_signals()
        worker.serve()


def run_work(arguments: argparse.Namespace) -> None:
    """Work one named claim, with no run."""
    logging.basicConfig(level=logging.INFO)
    app = App()
    with keep() as kept:
        print(make_harness(app, kept).work(arguments.claim_id, None, False).line)


def run_reset_agent(_: argparse.Namespace) -> None:
    """Clear the agent's checkpoints and memory."""
    print(persistence.clear())


def add_commands(subcommands: argparse._SubParsersAction) -> None:
    """Add the agent's subcommands to a parser."""
    worker = subcommands.add_parser("worker", help=run_worker.__doc__)
    worker.set_defaults(run=run_worker)
    work = subcommands.add_parser("work", help=run_work.__doc__)
    work.add_argument("claim_id", metavar="CLM-xxxx", help="The claim's id")
    work.set_defaults(run=run_work)
