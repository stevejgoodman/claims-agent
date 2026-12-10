"""The agent worker: it takes requested runs from the app and works them, polling
about every 10 s, and each poll is its heartbeat, during a run too."""

import logging
import os
import signal
import threading
from collections.abc import Callable
from typing import Any

from langgraph.types import RetryPolicy

from agent import settings
from agent.app import App, AppError
from agent.configuration import MODEL, REASONING_EFFORT
from agent.dispatcher import RETRY, work_run
from agent.harness import Harness, Models
from agent.models import chat_model
from agent.persistence import Persistence
from agent.tracing import flush_traces

log = logging.getLogger(__name__)

POLL_SECONDS = 10
ROUTE = "direct"
INTERRUPTED = 130


def make_models() -> Models:
    """The claim agent's model, and the security check's, which defaults to it."""
    return Models(
        chat_model(MODEL, REASONING_EFFORT),
        chat_model(settings.security_check_model(MODEL), REASONING_EFFORT),
    )


class Worker:
    """Polls the app for runs and works each with claim agents."""

    def __init__(
        self,
        app: App,
        harness: Harness,
        poll_seconds: float = POLL_SECONDS,
        retry: RetryPolicy = RETRY,
    ) -> None:
        self.app = app
        self.harness = harness
        self.poll_seconds = poll_seconds
        self.retry = retry
        self.stopping = threading.Event()

    def poll(self) -> dict[str, Any] | None:
        """Poll once, which is also the heartbeat, and work the run it takes."""
        run = self.app.next_run(ROUTE)
        if run is not None:
            self.work(run)
        return run

    def work(self, run: dict[str, Any]) -> list[str]:
        """Work one run with its claim agents, with a heartbeat kept going."""
        beating = threading.Event()
        beat = threading.Thread(target=self.heartbeat, args=(beating,))
        beat.start()
        try:
            reports = work_run(run, self.harness.work, self.app, self.retry)
        finally:
            beating.set()
            beat.join()
        for line in reports:
            log.info(line)
        return reports

    def heartbeat(self, done: threading.Event) -> None:
        """Poll while a run is worked, which keeps its heartbeat fresh and takes no
        other run, since only one runs at a time."""
        while not done.wait(self.poll_seconds):
            try:
                self.app.next_run(ROUTE)
            except Exception as error:  # the heartbeat must never stop the run
                log.warning("Heartbeat failed: %s", error)

    def serve(self) -> None:
        """Mark every running run stopped, then poll until told to stop."""
        self.app.stop_runs()
        while not self.stopping.is_set():
            try:
                taken = self.poll()
            except AppError as error:
                log.warning("Poll failed: %s", error)
                taken = None
            if taken is None:
                self.stopping.wait(self.poll_seconds)

    def shutdown(self, code: int, leave: Callable[[int], None] = os._exit) -> None:
        """Mark the running run stopped, and leave at once. Claims mid-step keep what
        they saved, and the next dispatch carries them on."""
        self.stopping.set()
        try:
            self.app.stop_runs()
        finally:
            flush_traces()
            leave(code)

    def stop_on_signals(self, leave: Callable[[int], None] = os._exit) -> None:
        """Shut down on Ctrl-C or SIGTERM."""

        def stop(number: int, _) -> None:
            self.shutdown(
                INTERRUPTED if number == signal.SIGINT else 128 + number, leave
            )

        signal.signal(signal.SIGINT, stop)
        signal.signal(signal.SIGTERM, stop)


def make_harness(app: App, kept: Persistence) -> Harness:
    """The harness over the real models."""
    return Harness(app, kept, make_models())
