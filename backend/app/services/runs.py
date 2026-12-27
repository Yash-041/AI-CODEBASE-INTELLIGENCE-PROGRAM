"""Analysis-run lifecycle, shared by the API and the worker."""

import logging
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import new_session
from app.errors import AppError, TransientError
from app.graph.build import GraphBuilder
from app.models import ACTIVE_STATUSES, AnalysisRun, Repository
from app.services.github import GitHubClient
from app.services.scanner import scan
from app.services.store import ResultWriter, ScanStopped, discard_results, touch_run

log = logging.getLogger("codeintel.runs")


def _now() -> datetime:
    return datetime.now(UTC)


def expire_stale(db: Session, repository_ids: list[uuid.UUID]) -> None:
    """Fail runs whose worker stopped reporting, so they never block a rescan."""
    cutoff = _now() - timedelta(seconds=get_settings().stale_run_seconds)
    expired = db.scalars(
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
        .returning(AnalysisRun.id)
        .execution_options(synchronize_session=False)
    ).all()
    db.commit()
    if expired:
        discard_results(list(expired))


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
            touch_run(db, self.run_id, stage=stage, files_done=done, files_total=total)
            db.commit()


def prune(repository_id: uuid.UUID | None = None) -> int:
    """Delete completed scans beyond the newest few of each branch. Everything that was read from
    the code goes with them; AI answers belong to the repository and stay."""
    age = func.row_number().over(
        partition_by=(AnalysisRun.repository_id, AnalysisRun.ref),
        order_by=(AnalysisRun.created_at.desc(), AnalysisRun.id),
    )
    ranked = select(AnalysisRun.id, age.label("age")).where(AnalysisRun.status == "completed")
    if repository_id:
        ranked = ranked.where(AnalysisRun.repository_id == repository_id)
    ranked = ranked.subquery()
    with new_session() as db:
        old = db.scalars(select(ranked.c.id).where(ranked.c.age > get_settings().kept_scans)).all()
        for run_id in old:  # one at a time, so no transaction gets large
            db.execute(delete(AnalysisRun).where(AnalysisRun.id == run_id))
            db.commit()
    return len(old)


def _build_graph(run_id: uuid.UUID, summary: dict, progress: ProgressReporter) -> dict:
    total = summary["files_included"]
    with new_session() as db:
        graph = GraphBuilder(db, run_id, lambda: progress("linking", total, total)).build()
        db.commit()
    return graph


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
            writer = ResultWriter(run_id)
            sha = claimed.commit_sha
            manifest = scan(client, owner, name, sha, settings, progress, writer.add)
            writer.flush()
        manifest.summary["graph"] = _build_graph(run_id, manifest.summary, progress)
        # Results become visible only here, so readers never see a partial scan.
        with new_session() as db:
            touch_run(
                db,
                run_id,
                status="completed",
                stage=None,
                summary=manifest.summary,
                warnings=manifest.warnings,
                completed_at=_now(),
            )
            db.commit()
        log.info("run %s completed", run_id)
        try:
            prune(claimed.repository_id)
        except Exception:  # the scan itself is fine, and the next one tries again
            log.exception("old scans of run %s could not be deleted", run_id)
    except ScanStopped, IntegrityError:
        discard_results([run_id])
        _update_scanning(run_id, status="cancelled", stage=None, completed_at=_now())
        log.info("run %s stopped", run_id)
    except TransientError as error:
        discard_results([run_id])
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
    discard_results([run_id])
    _update_scanning(
        run_id, status="failed", stage=None, error_code=code, error_message=message,
        completed_at=_now(),
    )  # fmt: skip
