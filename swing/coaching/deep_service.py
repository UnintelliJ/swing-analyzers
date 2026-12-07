"""Deep analysis use cases: run Claude in-app, export for Claude Code, import, list."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from concurrent.futures import Executor
from dataclasses import dataclass
from pathlib import Path

from swing.coaching.bundle import BundleBuilder, write_bundle
from swing.coaching.claude_api import (
    NO_CREDENTIALS,
    ClaudeFailed,
    ClaudeTransport,
    ClaudeUnavailable,
    credentials_available,
    request_content,
)
from swing.coaching.deep import AnalysisFormatError, Catalogue, analysis_schema, to_report
from swing.coaching.prompt import system_prompt
from swing.domain.coaching import CoachingReport, ReportSource
from swing.services import NotFound, SwingLibrary
from swing.sports.registry import module_for
from swing.storage.db import Database
from swing.storage.repositories import ReportRepository, StoredReport, Usage

log = logging.getLogger(__name__)

ANALYSIS_FILE = "analysis.json"


@dataclass(frozen=True)
class ReportView:
    """A stored report plus its parsed form (None while running, failed, or no longer valid)."""

    stored: StoredReport
    report: CoachingReport | None
    problem: str | None


class DeepAnalysisService:
    def __init__(self, db: Database, library: SwingLibrary, builder: BundleBuilder, exports: Path,
                 transport: Callable[[], ClaudeTransport], executor: Executor,
                 has_credentials: Callable[[], bool] = credentials_available) -> None:
        self._db = db
        self._library = library
        self._builder = builder
        self._exports = exports
        self._transport = transport
        self._executor = executor
        self._has_credentials = has_credentials

    @property
    def available(self) -> bool:
        return self._has_credentials()

    def recover(self) -> None:
        """At startup: analyses that were running when the app stopped will never finish."""
        with self._db.transaction(write=True) as c:
            count = ReportRepository(c).fail_interrupted()
        if count:
            log.info("marked %d interrupted deep analyses as failed", count)

    # --- in-app (Claude API) ---------------------------------------------------

    def start(self, swing_id: int) -> StoredReport:
        """Queue a deep analysis. Raises NotFound, or ClaudeUnavailable without credentials."""
        self._library.swing_detail(swing_id)  # NotFound for unknown swings
        if not self._has_credentials():
            raise ClaudeUnavailable(NO_CREDENTIALS)
        with self._db.transaction(write=True) as c:
            report = ReportRepository(c).start(swing_id, ReportSource.CLAUDE_API)
        self._executor.submit(self._run, report.id, swing_id)
        return report

    def _run(self, report_id: int, swing_id: int) -> None:
        try:
            bundle = self._builder.build(swing_id)
            catalogue = Catalogue.of(bundle.module)
            reply = self._transport().complete(system_prompt(bundle.module), request_content(bundle),
                                               analysis_schema(catalogue))
            payload = json.loads(reply.text)
            to_report(payload, catalogue, ReportSource.CLAUDE_API)  # validate before storing
            self._finish(report_id, payload, reply.model, reply.usage)
        except (ClaudeUnavailable, ClaudeFailed, AnalysisFormatError, NotFound) as exc:
            self._fail(report_id, str(exc))
        except json.JSONDecodeError:
            self._fail(report_id, "Claude's answer wasn't valid JSON.")
        except Exception as exc:  # keep the pool alive, record what happened
            log.exception("deep analysis %s failed", report_id)
            self._fail(report_id, f"Unexpected error: {type(exc).__name__}: {exc}")

    # --- Claude Code path ---------------------------------------------------------

    def export_dir(self, swing_id: int) -> Path:
        return self._exports / f"swing-{int(swing_id)}"

    def export(self, swing_id: int) -> Path:
        """Write the bundle Claude Code analyzes. Raises NotFound."""
        return write_bundle(self._builder.build(swing_id), self.export_dir(swing_id))

    def import_analysis(self, swing_id: int) -> StoredReport:
        """Store the analysis.json Claude Code wrote.

        Raises:
            NotFound: unknown swing.
            FileNotFoundError: no analysis.json yet.
            AnalysisFormatError: it doesn't match the contract (message lists the problems).
        """
        detail = self._library.swing_detail(swing_id)
        path = self.export_dir(swing_id) / ANALYSIS_FILE
        if not path.is_file():
            raise FileNotFoundError(f"no {ANALYSIS_FILE} in {path.parent}; ask Claude Code to analyze swing {swing_id}")
        try:
            payload = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            raise AnalysisFormatError(f"{ANALYSIS_FILE} isn't valid JSON: {exc}") from exc
        to_report(payload, Catalogue.of(module_for(detail.session.sport)), ReportSource.CLAUDE_CODE)
        with self._db.transaction(write=True) as c:
            repo = ReportRepository(c)
            report = repo.start(swing_id, ReportSource.CLAUDE_CODE)
            repo.finish(report.id, payload, "Claude Code", None)
            stored = repo.get(report.id)
        assert stored is not None
        return stored

    # --- reading --------------------------------------------------------------------

    def reports(self, swing_id: int) -> list[ReportView]:
        detail = self._library.swing_detail(swing_id)
        catalogue = Catalogue.of(module_for(detail.session.sport))
        with self._db.transaction() as c:
            stored = ReportRepository(c).list_for_swing(swing_id)
        return [self._view(s, catalogue) for s in stored]

    def report(self, report_id: int) -> ReportView:
        with self._db.transaction() as c:
            stored = ReportRepository(c).get(report_id)
        if stored is None:
            raise NotFound(f"report {report_id} not found")
        detail = self._library.swing_detail(stored.swing_id)
        return self._view(stored, Catalogue.of(module_for(detail.session.sport)))

    def delete(self, report_id: int) -> None:
        with self._db.transaction(write=True) as c:
            if not ReportRepository(c).delete(report_id):
                raise NotFound(f"report {report_id} not found")

    @staticmethod
    def _view(stored: StoredReport, catalogue: Catalogue) -> ReportView:
        if stored.status != "done" or stored.payload is None:
            return ReportView(stored, None, stored.error)
        try:
            return ReportView(stored, to_report(stored.payload, catalogue, stored.source), None)
        except AnalysisFormatError as exc:  # the catalogue changed since it was written
            return ReportView(stored, None, f"This report no longer matches the app's catalogue: {exc}")

    def _finish(self, report_id: int, payload: dict, model: str, usage: Usage) -> None:
        with self._db.transaction(write=True) as c:
            ReportRepository(c).finish(report_id, payload, model, usage)

    def _fail(self, report_id: int, message: str) -> None:
        with self._db.transaction(write=True) as c:
            ReportRepository(c).fail(report_id, message)
