"""Command line: `python -m swing serve | fetch-model | analyze`."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from swing.config import Settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="swing", description="Swing Analyzers")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the web app")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true", help="restart on code changes (development)")

    commands.add_parser("fetch-model", help="download the MediaPipe pose model")

    analyze = commands.add_parser("analyze", help="analyze one video without the web app (debugging)")
    analyze.add_argument("video", type=Path)
    analyze.add_argument("--handedness", choices=["right", "left"], default="right")
    analyze.add_argument("--view", choices=["auto", "face_on", "dtl"], default="auto")

    recent = commands.add_parser("recent", help="list recent swings with their ids")
    recent.add_argument("--limit", type=int, default=15)

    export = commands.add_parser("export-bundle", help="write a swing's bundle for Claude Code to analyze")
    export.add_argument("swing_id", type=int)

    importer = commands.add_parser("import-analysis", help="store the analysis.json Claude Code wrote")
    importer.add_argument("swing_id", type=int)

    commands.add_parser("golfers", help="list golfers with their ids")

    export_progress = commands.add_parser("export-progress", help="write a golfer's progress for Claude Code")
    export_progress.add_argument("profile_id", type=int)

    import_progress = commands.add_parser("import-progress", help="store the review.json Claude Code wrote")
    import_progress.add_argument("profile_id", type=int)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()

    if args.command == "fetch-model":
        from swing.pose.model_fetch import fetch_model

        path = fetch_model(settings.model_path)
        print(f"model ready at {path}")
        return 0

    if args.command == "serve":
        import uvicorn

        if not settings.model_path.is_file():
            print("pose model missing: run `uv run python -m swing fetch-model` first", file=sys.stderr)
            return 1
        if not settings.web_dist.is_dir():
            print("note: the web UI isn't built, so only /api is served. Run `npm --prefix web install` and "
                  "`npm --prefix web run build`, or use the Vite dev server (`npm --prefix web run dev`).",
                  file=sys.stderr)
        # Bound to localhost only: the app has no login and holds personal video.
        uvicorn.run("swing.api.main:app", host="127.0.0.1", port=args.port, reload=args.reload,
                    reload_dirs=["swing"] if args.reload else None)
        return 0

    if args.command == "analyze":
        return _analyze(settings, args.video, args.handedness, args.view)
    if args.command in ("recent", "export-bundle", "import-analysis", "golfers", "export-progress",
                        "import-progress"):
        return _claude_code(settings, args)
    return 2


def _claude_code(settings: Settings, args: argparse.Namespace) -> int:
    """The Claude Code side of the loop. Works directly on the database; no server needed."""
    import json

    from swing.app_services import build_services
    from swing.coaching.deep import AnalysisFormatError
    from swing.services import NotFound

    def no_estimator():
        raise RuntimeError("pose estimation isn't available from this command")

    services = build_services(settings, no_estimator)
    services.db.migrate()
    try:
        if args.command == "recent":
            for profile in services.library.list_profiles():
                for d in services.library.history(profile.id, limit=args.limit):
                    top = next((f.key for f in d.findings if f.is_confident), "-")
                    view = d.recording.capture.camera_view.value if d.recording.capture.camera_view else "?"
                    print(f"swing {d.swing.id:>4}  {profile.name:<16} {d.session.started_at.date()}  "
                          f"{d.recording.capture.club or '':<10} {view:<8} top fault: {top}")
            return 0
        if args.command == "golfers":
            for profile in services.library.list_profiles():
                print(f"golfer {profile.id:>3}  {profile.name}")
            return 0
        if args.command == "export-progress":
            directory = services.reviews.export(args.profile_id)
            print(json.dumps({
                "directory": str(directory),
                "instructions": str(directory / "instructions.md"),
                "facts": str(directory / "progress.json"),
                "schema": str(directory / "review.schema.json"),
                "write_review_to": str(directory / "review.json"),
            }, indent=2))
            return 0
        if args.command == "import-progress":
            stored = services.reviews.import_review(args.profile_id)
            print(f"imported progress review {stored.id}; it's in the app on the golfer's Progress page")
            return 0
        if args.command == "export-bundle":
            directory = services.deep.export(args.swing_id)
            print(json.dumps({
                "directory": str(directory),
                "instructions": str(directory / "instructions.md"),
                "facts": str(directory / "bundle.json"),
                "frames": sorted(str(p) for p in (directory / "frames").glob("*.jpg")),
                "schema": str(directory / "analysis.schema.json"),
                "write_analysis_to": str(directory / "analysis.json"),
            }, indent=2))
            return 0
        stored = services.deep.import_analysis(args.swing_id)
        print(f"imported report {stored.id} for swing {args.swing_id}; it's in the app under Coaching")
        return 0
    except NotFound as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (AnalysisFormatError, FileNotFoundError) as exc:
        print(f"analysis.json needs fixing: {exc}", file=sys.stderr)
        return 1
    finally:
        services.claude_pool.shutdown(wait=False)


def _analyze(settings: Settings, video: Path, handedness: str, view: str) -> int:
    import tempfile

    from swing.domain.body import Handedness
    from swing.domain.records import CameraView
    from swing.pose.mediapipe_estimator import MediaPipeEstimator
    from swing.pose.smoothing import clean
    from swing.pose.video import OpenCvVideo, normalize_video
    from swing.sports.base import AnalysisError, AthleteContext
    from swing.sports.golf.module import GolfModule

    with tempfile.TemporaryDirectory() as tmp:
        normalized = Path(tmp) / "video.mp4"
        normalize_video(video, normalized)
        track = MediaPipeEstimator(settings.model_path).estimate(OpenCvVideo(normalized))
    athlete = AthleteContext(Handedness(handedness), None, None if view == "auto" else CameraView(view))
    try:
        result = GolfModule().analyze(clean(track), athlete)
    except AnalysisError as exc:
        print(f"analysis failed: {exc}", file=sys.stderr)
        return 1
    print(f"view: {result.view.label}{' (detected)' if result.view_detected else ''}")
    for i, swing in enumerate(result.swings, 1):
        print(f"\nswing {i}: frames {swing.start_frame}-{swing.end_frame}  {swing.timeline}")
        for metric in swing.metrics:
            print(f"  {metric.key:28} {metric.value:8.2f}   confidence {metric.confidence:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
