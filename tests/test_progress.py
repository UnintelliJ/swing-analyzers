"""Progress over time: change detection, trends, fault rates, drills, Claude reviews."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import ClassVar

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from swing.analysis.progress import Verdict, compare
from swing.api.app import create_app
from swing.config import Settings
from swing.domain.metrics import Range
from swing.domain.pose import PoseTrack
from swing.pose.estimator import ProgressCallback, VideoSource
from tests.synthetic import Golfer, SwingScript, golfer_track
from tests.test_deep_analysis import FakeClaude, valid_payload

FPS = 30.0
TYPICAL = Range(3, 15)


# --- change detection ----------------------------------------------------------------


def test_too_few_swings_is_no_verdict():
    assert compare([1, 2], [5, 6, 7], TYPICAL) is None


def test_moving_into_the_typical_range_is_better():
    change = compare([0.0, 0.5, -0.5, 0.2], [8.0, 8.5, 7.5], TYPICAL)
    assert change.verdict is Verdict.BETTER and change.delta == pytest.approx(8.0, abs=0.5)


def test_moving_out_of_it_is_worse():
    assert compare([8.0, 8.5, 7.5], [20.0, 21.0, 19.5], TYPICAL).verdict is Verdict.WORSE


def test_noise_is_steady():
    # Medians differ by less than half the swing-to-swing spread.
    assert compare([0, 6, 2, 9, 1], [3, 8, 0], TYPICAL).verdict is Verdict.STEADY


def test_moving_around_inside_the_range_is_steady():
    assert compare([5.0, 5.2, 4.8], [12.0, 12.2, 11.8], TYPICAL).verdict is Verdict.STEADY


# --- through the API ----------------------------------------------------------------------


def golfer(shift_px: float) -> Golfer:
    """Face-on, three swings in one clip; pelvis shifts `shift_px` toward the target by impact."""
    return Golfer(pelvis_toward_target_at_impact=shift_px, scripts=(SwingScript(),) * 3, gap_s=2.0)


class ScriptedEstimator:
    """Returns whichever golfer the test queued for the next upload."""

    queue: ClassVar[list[Golfer]] = []

    def estimate(self, video: VideoSource, progress: ProgressCallback | None = None) -> PoseTrack:
        return golfer_track(ScriptedEstimator.queue.pop(0), fps=video.fps)


@pytest.fixture
def client(tmp_path):
    ScriptedEstimator.queue = []
    settings = Settings(data_dir=tmp_path / "data", model_path=tmp_path / "unused.task")
    app = create_app(settings, ScriptedEstimator, claude_transport=FakeClaude, has_credentials=lambda: True)
    with TestClient(app) as c:
        c.app_state = app.state
        yield c


def upload_session(client, tmp_path, profile_id: int, g: Golfer, name: str) -> int:
    session = client.post(f"/api/profiles/{profile_id}/sessions", json={"location": name}).json()
    frames = golfer_track(g, fps=FPS).frame_count
    path = tmp_path / f"{name}.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (96, 160))
    for i in range(frames):
        writer.write(np.full((160, 96, 3), i % 200, dtype=np.uint8))
    writer.release()
    ScriptedEstimator.queue.append(g)
    with open(path, "rb") as fh:
        response = client.post(f"/api/sessions/{session['id']}/recordings", files={"file": (path.name, fh)})
    assert response.status_code == 202
    assert client.app_state.worker.wait_until_idle(timeout=120)
    return session["id"]


@pytest.fixture
def golfer_id(client) -> int:
    return client.post("/api/profiles", json={"name": "Owen", "handedness": "right", "goals": "break 80"}).json()["id"]


def test_trends_and_fault_rates(client, tmp_path, golfer_id):
    upload_session(client, tmp_path, golfer_id, golfer(0), "before")
    upload_session(client, tmp_path, golfer_id, golfer(30), "after")
    p = client.get(f"/api/profiles/{golfer_id}/progress").json()
    assert p["view"] == "face_on" and [s["swings"] for s in p["sessions"]] == [3, 3]

    shift = next(m for m in p["metrics"] if m["key"] == "pelvis_shift_p1_p7")
    assert len(shift["points"]) == 6 and len(shift["sessions"]) == 2
    assert shift["change"]["verdict"] == "better"

    weight_back = next(f for f in p["faults"] if f["key"] == "no_weight_shift")
    assert [s["with_fault"] for s in weight_back["by_session"]] == [3, 0]
    assert weight_back["overall"] == pytest.approx(0.5)

    swings = client.get(f"/api/profiles/{golfer_id}/swings", params={"view": "face_on"}).json()
    assert len(swings) == 6 and client.get(f"/api/profiles/{golfer_id}/swings", params={"view": "dtl"}).json() == []


def test_drill_effect_compares_before_and_after_starting(client, tmp_path, golfer_id):
    upload_session(client, tmp_path, golfer_id, golfer(0), "before")
    time.sleep(1.1)  # timestamps have one-second resolution
    added = client.post(f"/api/profiles/{golfer_id}/drills",
                        json={"drill_key": "step_drill", "fault_key": "no_weight_shift"})
    assert added.status_code == 201
    effect = added.json()["effects"][0]
    assert effect["metric_key"] == "pelvis_shift_p1_p7" and effect["after_swings"] == 0 and effect["verdict"] is None

    time.sleep(1.1)
    upload_session(client, tmp_path, golfer_id, golfer(30), "after")
    drill = client.get(f"/api/profiles/{golfer_id}/drills").json()[0]
    assert drill["effects"][0]["before_swings"] == 3 and drill["effects"][0]["after_swings"] == 3
    assert drill["effects"][0]["verdict"] == "better"


def test_drill_list_life_cycle(client, golfer_id):
    added = client.post(f"/api/profiles/{golfer_id}/drills", json={"drill_key": "feet_together"}).json()
    again = client.post(f"/api/profiles/{golfer_id}/drills", json={"drill_key": "feet_together"})
    assert again.status_code == 409  # already active
    assert client.post(f"/api/profiles/{golfer_id}/drills", json={"drill_key": "nope"}).status_code == 404

    practised = client.post(f"/api/drill-assignments/{added['id']}/practice", json={"note": "20 balls"}).json()
    assert practised["practice_count"] == 1 and practised["last_practiced"]
    done = client.patch(f"/api/drill-assignments/{added['id']}", json={"status": "done"}).json()
    assert done["status"] == "done" and done["closed_at"]
    # Finished drills don't block assigning it again.
    assert client.post(f"/api/profiles/{golfer_id}/drills", json={"drill_key": "feet_together"}).status_code == 201
    assert client.delete(f"/api/drill-assignments/{added['id']}").status_code == 204


def test_custom_drill_from_a_claude_report(client, tmp_path, golfer_id):
    upload_session(client, tmp_path, golfer_id, golfer(0), "s")
    swing_id = client.get(f"/api/profiles/{golfer_id}/swings").json()[0]["id"]
    exported = client.post(f"/api/swings/{swing_id}/reports/export").json()
    Path(exported["analysis_file"]).write_text(json.dumps(valid_payload()))
    report = client.post(f"/api/swings/{swing_id}/reports/import").json()
    assigned = client.post(f"/api/reports/{report['id']}/drills/1")  # index 1 is the custom "Wall bump"
    assert assigned.status_code == 201
    assert assigned.json()["custom"] and assigned.json()["drill"]["name"] == "Wall bump"
    assert client.post(f"/api/reports/{report['id']}/drills/9").status_code == 404


def review_payload(**overrides):
    payload = {
        "headline": "Your hips are finally getting to the target.",
        "trends": [{"subject": "Hip shift", "direction": "better", "note": "Up from 0 to 8 cm."}],
        "working": ["The step drill."],
        "not_working": [],
        "focus_next": {"fault_key": "slide", "name": "Don't overdo the shift", "why": "Keep it under 15 cm."},
        "drills": [{"drill_key": "step_drill", "action": "keep", "reason": "It's working."}],
        "plan": ["Two sessions a week."],
        "film_next": [],
        "caveats": ["Only two sessions."],
    }
    payload.update(overrides)
    return payload


def test_progress_review_in_app_and_from_claude_code(client, tmp_path, golfer_id):
    upload_session(client, tmp_path, golfer_id, golfer(0), "s")

    FakeClaude.reply = json.dumps(review_payload())
    assert client.post(f"/api/profiles/{golfer_id}/reviews/claude").status_code == 202
    client.app_state.services.claude_pool.submit(lambda: None).result(timeout=30)
    review = client.get(f"/api/profiles/{golfer_id}/reviews").json()[0]
    assert review["status"] == "done", review["error"]
    assert review["review"]["focus_next"]["fault_key"] == "slide"
    assert "Owen" not in json.dumps(FakeClaude.calls[-1]["content"])  # no names sent

    exported = client.post(f"/api/profiles/{golfer_id}/reviews/export").json()
    facts = json.loads((Path(exported["directory"]) / "progress.json").read_text())
    assert facts["golfer"]["goals"] == "break 80" and facts["views"][0]["metrics"]
    Path(exported["analysis_file"]).write_text(json.dumps(review_payload(drills=[{"drill_key": "x", "action": "keep",
                                                                                   "reason": "?"}])))
    assert client.post(f"/api/profiles/{golfer_id}/reviews/import").status_code == 422
    Path(exported["analysis_file"]).write_text(json.dumps(review_payload()))
    imported = client.post(f"/api/profiles/{golfer_id}/reviews/import")
    assert imported.status_code == 201 and imported.json()["source"] == "claude_code"
    assert len(client.get(f"/api/profiles/{golfer_id}/reviews").json()) == 2


def test_review_needs_swings(client, golfer_id):
    assert client.post(f"/api/profiles/{golfer_id}/reviews/claude").status_code == 404
