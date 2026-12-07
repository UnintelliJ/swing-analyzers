"""Assembling the application's services (shared by the web app and the CLI)."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from swing.analysis.service import RecordingAnalyzer
from swing.coaching.bundle import BundleBuilder
from swing.coaching.claude_api import AnthropicTransport, ClaudeTransport, credentials_available
from swing.coaching.deep_service import DeepAnalysisService
from swing.coaching.drill_service import DrillService
from swing.coaching.progress_review import ProgressReviewService
from swing.coaching.teach import TeachTapes
from swing.config import Settings
from swing.jobs.worker import AnalysisWorker, ProgressBoard
from swing.pose.estimator import PoseEstimator
from swing.services import SwingLibrary
from swing.storage.db import Database
from swing.storage.media import MediaStore

# Claude calls are slow (tens of seconds) but cheap on this machine: a couple
# in parallel, on their own pool, so they never hold up pose analysis.
CLAUDE_WORKERS = 2


@dataclass(frozen=True)
class Services:
    db: Database
    media: MediaStore
    worker: AnalysisWorker
    library: SwingLibrary
    builder: BundleBuilder
    deep: DeepAnalysisService
    drills: DrillService
    reviews: ProgressReviewService
    tapes: TeachTapes
    claude_pool: ThreadPoolExecutor


def build_services(
    settings: Settings,
    estimator_factory: Callable[[], PoseEstimator],
    claude_transport: Callable[[], ClaudeTransport] = AnthropicTransport,
    has_credentials: Callable[[], bool] = credentials_available,
) -> Services:
    db = Database(settings.db_path)
    media = MediaStore(settings.media_dir)
    progress = ProgressBoard()
    worker = AnalysisWorker(lambda: RecordingAnalyzer(db, media, estimator_factory(), progress.update))
    library = SwingLibrary(db, media, worker.submit, progress)
    builder = BundleBuilder(library, media)
    pool = ThreadPoolExecutor(max_workers=CLAUDE_WORKERS, thread_name_prefix="claude")
    deep = DeepAnalysisService(db, library, builder, settings.exports_dir, claude_transport, pool, has_credentials)
    drills = DrillService(db, library, deep)
    reviews = ProgressReviewService(db, library, drills, settings.exports_dir, claude_transport, pool, has_credentials)
    tapes = TeachTapes(settings.exports_dir / "teach-tapes")
    return Services(db, media, worker, library, builder, deep, drills, reviews, tapes, pool)
