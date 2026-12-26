"""Analysis worker. Run with: uv run dramatiq app.worker --processes 1 --threads 2"""

import logging
import uuid

import dramatiq
from dramatiq.brokers.redis import RedisBroker

from app.config import get_settings
from app.errors import TransientError
from app.services.runs import execute_run

dramatiq.set_broker(RedisBroker(url=get_settings().redis_url))
logging.getLogger("httpx").setLevel(logging.WARNING)


@dramatiq.actor(
    queue_name="scans",
    max_retries=5,
    # The scan enforces its own budget; this is the backstop.
    time_limit=(get_settings().scan_timeout_seconds + 120) * 1000,
)
def scan_repository(run_id: str) -> None:
    try:
        execute_run(uuid.UUID(run_id))
    except TransientError as error:
        raise dramatiq.errors.Retry(error.message, delay=15_000) from None


def enqueue_scan(run_id: uuid.UUID) -> None:
    scan_repository.send(str(run_id))
