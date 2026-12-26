"""Writes scan results in batches, so a large repository is never held in memory."""

import uuid

from sqlalchemy import delete, func, insert, update

from app.db import new_session
from app.models import AnalysisRun, CallSite, Export, File, FileContent, Import, Route, Symbol
from app.parsers.model import ParsedFile
from app.services.scanner import ManifestEntry

MAX_ROWS = 5_000
MAX_BYTES = 8_000_000


class ScanStopped(Exception):
    """The run was cancelled, deleted or expired while the worker was busy."""


def touch_run(db, run_id: uuid.UUID, **values) -> None:
    """Update a run and its heartbeat, but only while it is still ours to work on."""
    row = db.execute(
        update(AnalysisRun)
        .where(
            AnalysisRun.id == run_id,
            AnalysisRun.status == "scanning",
            AnalysisRun.cancel_requested.is_(False),
        )
        .values(updated_at=func.now(), **values)
    )
    if row.rowcount == 0:
        db.rollback()
        raise ScanStopped


def discard_results(run_ids: list[uuid.UUID]) -> None:
    """Remove partial results of runs that did not complete. Everything cascades from files."""
    with new_session() as db:
        db.execute(delete(File).where(File.analysis_run_id.in_(run_ids)))
        db.commit()


class ResultWriter:
    # Parents before children, so foreign keys always hold.
    TABLES = (File, FileContent, Symbol, Import, Export, CallSite, Route)

    def __init__(self, run_id: uuid.UUID):
        self.run_id = run_id
        self._reset()

    def _reset(self) -> None:
        self.rows: dict[type, list[dict]] = {table: [] for table in self.TABLES}
        self.row_count = 0
        self.byte_count = 0

    def _add(self, table: type, **row) -> None:
        self.rows[table].append(row)
        self.row_count += 1

    def add(self, entry: ManifestEntry, content: str | None, parsed: ParsedFile | None) -> None:
        file_id = uuid.uuid4()
        self._add(File, id=file_id, analysis_run_id=self.run_id, **vars(entry))
        if content is not None:
            self._add(FileContent, file_id=file_id, content=content)
            self.byte_count += len(content)
        if parsed is not None:
            self._add_facts(file_id, parsed)
        if self.row_count >= MAX_ROWS or self.byte_count >= MAX_BYTES:
            self.flush()

    def _add_facts(self, file_id: uuid.UUID, parsed: ParsedFile) -> None:
        ids = [uuid.uuid4() for _ in parsed.symbols]

        def ref(index: int | None) -> uuid.UUID | None:
            return None if index is None else ids[index]

        for symbol_id, symbol in zip(ids, parsed.symbols, strict=True):
            fields = vars(symbol) | {"id": symbol_id, "file_id": file_id}
            fields["parent_id"] = ref(fields.pop("parent"))
            self._add(Symbol, analysis_run_id=self.run_id, **fields)
        for item in parsed.imports:
            fields = vars(item) | {"id": uuid.uuid4(), "file_id": file_id}
            fields["symbol_id"] = ref(fields.pop("scope"))
            self._add(Import, **fields)
        for item in parsed.exports:
            self._add(Export, id=uuid.uuid4(), file_id=file_id, **vars(item))
        for item in parsed.calls:
            fields = vars(item) | {"id": uuid.uuid4(), "file_id": file_id}
            fields["caller_id"] = ref(fields.pop("scope"))
            self._add(CallSite, **fields)
        for item in parsed.routes:
            fields = vars(item) | {"id": uuid.uuid4(), "file_id": file_id}
            fields["handler_id"] = ref(fields.pop("symbol"))
            self._add(Route, analysis_run_id=self.run_id, **fields)

    def flush(self) -> None:
        with new_session() as db:
            touch_run(db, self.run_id)
            for table, rows in self.rows.items():
                if rows:
                    db.execute(insert(table.__table__), rows)
            db.commit()
        self._reset()
