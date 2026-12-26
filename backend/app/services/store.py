"""Writes scan results in batches, so a large repository is never held in memory."""

import time
import uuid

from psycopg.types.json import Jsonb
from sqlalchemy import Table, delete, func, update
from sqlalchemy.orm import Session

from app.db import new_session
from app.models import AnalysisRun, CallSite, Export, File, FileContent, Import, Node, Route, Symbol
from app.parsers.model import ParsedFile
from app.services.scanner import ManifestEntry

MAX_ROWS = 5_000
MAX_BYTES = 8_000_000
MAX_WAIT = 1.0  # seconds, so that the progress screen has something to show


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
    """Remove partial results of runs that did not complete. The rest cascades from these."""
    with new_session() as db:
        db.execute(delete(Node).where(Node.analysis_run_id.in_(run_ids)))
        db.execute(delete(File).where(File.analysis_run_id.in_(run_ids)))
        db.commit()


def _copy_rows(db: Session, table: Table, rows: list[dict]) -> None:
    """Load rows with COPY, which is several times faster than INSERT. It bypasses SQLAlchemy, so
    every column without a database default must be given."""
    columns = list(rows[0])
    names = ", ".join(table.c[column].name for column in columns)
    cursor = db.connection().connection.driver_connection.cursor()
    with cursor, cursor.copy(f"COPY {table.name} ({names}) FROM STDIN") as copy:
        for row in rows:
            values = (row[column] for column in columns)
            copy.write_row([Jsonb(v) if isinstance(v, dict | list) else v for v in values])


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
        self.last_flush = time.monotonic()

    def _add(self, table: type, **row) -> None:
        self.rows[table].append(row)
        self.row_count += 1

    def add(self, entry: ManifestEntry, content: str | None, parsed: ParsedFile | None) -> None:
        file_id = uuid.uuid4()
        facts = {}
        if parsed is not None:
            facts = {
                "variables": {name: vars(v) for name, v in parsed.variables.items()},
                "routers": {name: vars(r) for name, r in parsed.routers.items()},
                "mounts": [vars(m) for m in parsed.mounts],
            }
        self._add(File, id=file_id, analysis_run_id=self.run_id, module_facts=facts, **vars(entry))
        if content is not None:
            self._add(FileContent, file_id=file_id, content=content)
            self.byte_count += len(content)
        if parsed is not None:
            self._add_facts(file_id, parsed)
        waited = time.monotonic() - self.last_flush
        if self.row_count >= MAX_ROWS or self.byte_count >= MAX_BYTES or waited >= MAX_WAIT:
            self.flush()

    def _add_facts(self, file_id: uuid.UUID, parsed: ParsedFile) -> None:
        ids = [uuid.uuid4() for _ in parsed.symbols]

        def ref(index: int | None) -> uuid.UUID | None:
            return None if index is None else ids[index]

        for symbol_id, symbol in zip(ids, parsed.symbols, strict=True):
            fields = vars(symbol) | {"id": symbol_id, "file_id": file_id}
            fields["parent_id"] = ref(fields.pop("parent"))
            hints = {key: fields.pop(key) for key in ("attributes", "constants", "block")}
            fields["details"] = symbol.details | {k: v for k, v in hints.items() if v}
            self._add(Symbol, analysis_run_id=self.run_id, **fields)
        for item in parsed.imports:
            fields = vars(item) | {"id": uuid.uuid4(), "file_id": file_id}
            fields["symbol_id"] = ref(fields.pop("scope"))
            self._add(Import, **fields)
        for item in parsed.exports:
            self._add(Export, id=uuid.uuid4(), file_id=file_id, **vars(item))
        for item in (*parsed.calls, *parsed.references):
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
                    _copy_rows(db, table.__table__, rows)
            db.commit()
        self._reset()
