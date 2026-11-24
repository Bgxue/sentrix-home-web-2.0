"""Opt-in daily recap postprocessing and crash/retry recovery."""

import logging
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sentrix.bootstrap.container import Container

from sentrix.application.memories.daily_recaps import BuildDailyRecaps
from sentrix.infrastructure.persistence.repositories.daily_recaps import SqliteDailyRecaps

log = logging.getLogger(__name__)


def build_daily_recaps(container: "Container") -> BuildDailyRecaps:
    return BuildDailyRecaps(
        SqliteDailyRecaps(container.database),
        container.chat_model,
        generation_guard=container.database.model_generation,
    )


def refresh_daily_recaps(container: "Container", scope_id: str) -> dict[str, int]:
    if not getattr(container.settings, "daily_recaps_enabled", False):
        return {"completed": 0, "failed": 0}
    with container.database.advisory_lock("daily-recap:" + scope_id):
        return build_daily_recaps(container).execute(scope_id)


class DailyRecapWorker:
    def __init__(self, container: "Container") -> None:
        self.container = container
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        if not self.container.settings.daily_recaps_enabled:
            return
        self.thread = threading.Thread(target=self.run, name="daily-recap-recovery", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=1)

    def run(self) -> None:
        while not self.stop_event.wait(10):
            try:
                repo = SqliteDailyRecaps(self.container.database)
                for scope in repo.due_scopes():
                    if self.stop_event.is_set():
                        return
                    with self.container.database.advisory_lock("daily-recap:" + scope):
                        build_daily_recaps(self.container).execute(scope, queue=False)
            except Exception:
                log.exception("Daily recap recovery failed")
