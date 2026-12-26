"""Analysis-run lifecycle, shared by the API and the worker."""

import logging
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import new_session
from app.errors import AppError, TransientError
from app.models import ACTIVE_STATUSES, AnalysisRun, File, Repository
from app.services.github import GitHubClient
from app.services.scanner import Manifest, scan

log = logging.getLogger("codeintel.runs")


class ScanStopped(Exception):
    """The run was cancelled, deleted or expired while the worker was busy."""


def _now() -> datetime:
    return datetime.now(UTC)


def expire_stale(db: Session, repository_ids: list[uuid.UUID]) -> None:
    """Fail runs whose worker stopped reporting, so they never block a rescan."""
    cutoff = _now() - timedelta(seconds=get_settings().stale_run_seconds)
    db.execute(
        update(AnalysisRun)
        .where(
            AnalysisRun.repository_id.in_(repository_ids),
            AnalysisRun.status.in_(ACTIVE_STATUSES),
            AnalysisRun.updated_at < cutoff,
        )
        .values(
            status="failed",
            error_code="stalled",
            error_message="The scan stopped responding. Check that the worker is running, "
            "then scan again.",
            completed_at=_now(),
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()


def request_cancel(db: Session, run_id: uuid.UUID) -> None:
    queued = db.execute(
        update(AnalysisRun)
        .where(AnalysisRun.id == run_id, AnalysisRun.status == "queued")
        .values(status="cancelled", completed_at=_now())
        .execution_options(synchronize_session=False)
    )
    if queued.rowcount == 0:
        db.execute(
            update(AnalysisRun)
            .where(AnalysisRun.id == run_id, AnalysisRun.status == "scanning")
            .values(cancel_requested=True)
            .execution_options(synchronize_session=False)
        )
    db.commit()


def _update_scanning(run_id: uuid.UUID, **values) -> bool:
    """Write only while the run is still ours. Returns False if it is not."""
    with new_session() as db:
        result = db.execute(
            update(AnalysisRun)
            .where(AnalysisRun.id == run_id, AnalysisRun.status == "scanning")
            .values(updated_at=_now(), **values)
        )
        db.commit()
        return result.rowcount == 1


class ProgressReporter:
    """Saves progress at most once a second, and stops the scan when asked to."""

    def __init__(self, run_id: uuid.UUID, budget_seconds: int):
        self.run_id = run_id
        self.deadline = time.monotonic() + budget_seconds
        self.last_write = 0.0
        self.last_stage = ""

    def __call__(self, stage: str, done: int, total: int) -> None:
        now = time.monotonic()
        if now > self.deadline:
            raise AppError(
                422, "scan_timeout", "The scan took too long. The repository may be too large."
            )
        if stage == self.last_stage and now - self.last_write < 1:
            return
        self.last_stage, self.last_write = stage, now
        with new_session() as db:
            row = db.execute(
                update(AnalysisRun)
                .where(
                    AnalysisRun.id == self.run_id,
                    AnalysisRun.status == "scanning",
                    AnalysisRun.cancel_requested.is_(False),
                )
                .values(stage=stage, files_done=done, files_total=total, updated_at=_now())
            )
            db.commit()
        if row.rowcount == 0:
            raise ScanStopped


def _save(run_id: uuid.UUID, manifest: Manifest) -> None:
    """Store the manifest and mark the run completed in one transaction."""
    with new_session() as db:
        run = db.scalar(
            select(AnalysisRun)
            .where(AnalysisRun.id == run_id, AnalysisRun.status == "scanning")
            .with_for_update()
        )
        if run is None or run.cancel_requested:
            raise ScanStopped
        rows = [{"analysis_run_id": run_id, **vars(entry)} for entry in manifest.entries]
        if rows:
            db.execute(insert(File), rows)
        run.status, run.stage = "completed", None
        run.summary, run.warnings = manifest.summary, manifest.warnings
        run.completed_at = run.updated_at = _now()
        db.commit()


def execute_run(run_id: uuid.UUID, github: GitHubClient | None = None) -> None:
    """Run one scan. Raises TransientError when the caller should retry it later."""
    settings = get_settings()
    with new_session() as db:
        # Claiming is atomic, so a job delivered twice only runs once.
        claimed = db.execute(
            update(AnalysisRun)
            .where(AnalysisRun.id == run_id, AnalysisRun.status == "queued")
            .values(
                status="scanning",
                attempts=AnalysisRun.attempts + 1,
                started_at=_now(),
                updated_at=_now(),
            )
            .returning(AnalysisRun.repository_id, AnalysisRun.commit_sha, AnalysisRun.attempts)
        ).first()
        if claimed is None:
            db.rollback()
            log.info("run %s is no longer queued; skipping", run_id)
            return
        repo = db.get_one(Repository, claimed.repository_id)
        owner, name = repo.owner, repo.name
        db.commit()

    try:
        with github or GitHubClient() as client:
            progress = ProgressReporter(run_id, settings.scan_timeout_seconds)
            _save(run_id, scan(client, owner, name, claimed.commit_sha, settings, progress))
        log.info("run %s completed", run_id)
    except (ScanStopped, IntegrityError):
        _update_scanning(run_id, status="cancelled", stage=None, completed_at=_now())
        log.info("run %s stopped", run_id)
    except TransientError as error:
        if claimed.attempts < settings.max_scan_attempts:
            log.warning("run %s hit %s; will retry", run_id, error.code)
            if _update_scanning(run_id, status="queued", stage=None):
                raise
        else:
            _fail(run_id, error.code, error.message)
    except AppError as error:
        _fail(run_id, error.code, error.message)
    except Exception:
        log.exception("run %s crashed", run_id)
        _fail(run_id, "internal_error", "The scan failed because of an unexpected error.")


def _fail(run_id: uuid.UUID, code: str, message: str) -> None:
    log.warning("run %s failed: %s", run_id, code)
    _update_scanning(
        run_id, status="failed", stage=None, error_code=code, error_message=message,
        completed_at=_now(),
    )  # fmt: skip
