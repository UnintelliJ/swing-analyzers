"""End to end through HTTP: profile -> session -> upload -> analysis -> swing view.

Uses the real app, database, media store, ffmpeg and worker thread; only
the pose model is faked (it returns a scripted golfer).
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from swing.api.app import create_app
from swing.config import Settings
from swing.domain.pose import PoseTrack
from swing.pose.estimator import ProgressCallback, VideoSource
from tests.synthetic import Golfer, golfer_track

FPS = 30.0


class FakeEstimator:
    """Returns the scripted swing, one frame per decoded video frame."""

    def estimate(self, video: VideoSource, progress: ProgressCallback | None = None) -> PoseTrack:
        count = sum(1 for _ in video.frames())
        track = golfer_track(Golfer(), fps=video.fps)
        assert count == track.frame_count, "test video and script must have the same length"
        return track


@pytest.fixture
def video_file(tmp_path) -> Path:
    """A tiny real video with as many frames as the scripted swing."""
    frames = golfer_track(Golfer(), fps=FPS).frame_count
    path = tmp_path / "My Swing.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (64, 112))
    for i in range(frames):
        writer.write(np.full((112, 64, 3), i % 255, dtype=np.uint8))
    writer.release()
    return path


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", model_path=tmp_path / "unused.task")
    app = create_app(settings, FakeEstimator)
    with TestClient(app) as test_client:
        test_client.app_state = app.state
        yield test_client


def upload(client, session_id: int, video: Path, **form) -> dict:
    with open(video, "rb") as fh:
        response = client.post(f"/api/sessions/{session_id}/recordings",
                               files={"file": (video.name, fh, "video/mp4")}, data=form)
    assert response.status_code == 202, response.text
    return response.json()


def test_full_flow(client, video_file, tmp_path):
    profile = client.post("/api/profiles", json={"name": "Owen", "handedness": "right", "height_cm": 180}).json()
    session = client.post(f"/api/profiles/{profile['id']}/sessions", json={"location": "Range"}).json()

    recording = upload(client, session["id"], video_file, club="7 iron")
    assert recording["status"] == "pending"
    assert client.app_state.worker.wait_until_idle(timeout=60)

    recording = client.get(f"/api/recordings/{recording['id']}").json()
    assert recording["status"] == "analyzed", recording["error"]
    assert recording["camera_view"] == "face_on" and recording["view_detected"]
    assert len(recording["swings"]) == 1

    swing = client.get(f"/api/swings/{recording['swings'][0]['id']}").json()
    assert swing["phases"][0]["key"] == "P1"
    keys = {m["key"] for m in swing["metrics"]}
    assert {"tempo_ratio", "pelvis_shift_p1_p7"} <= keys
    assert all(m["status"] in {"within", "below", "above", "no_range"} for m in swing["metrics"])

    pose = client.get(f"/api/recordings/{recording['id']}/pose",
                      params={"start": swing["swing"]["start_frame"], "end": swing["swing"]["end_frame"]}).json()
    assert len(pose["frames"]) == swing["swing"]["end_frame"] - swing["swing"]["start_frame"]
    assert len(pose["frames"][0]) == 33

    video = client.get(f"/api/recordings/{recording['id']}/video", headers={"Range": "bytes=0-99"})
    assert video.status_code == 206 and len(video.content) == 100  # seeking needs range requests

    notes = client.patch(f"/api/swings/{swing['swing']['id']}", json={"shot_outcome": "slice", "feel_note": " late "})
    assert notes.json()["shot_outcome"] == "slice" and notes.json()["feel_note"] == "late"

    sessions = client.get(f"/api/profiles/{profile['id']}/sessions").json()
    assert sessions[0]["swing_count"] == 1

    media_dir = tmp_path / "data" / "media" / "recordings" / str(recording["id"])
    assert (media_dir / "video.mp4").is_file()
    assert client.delete(f"/api/profiles/{profile['id']}").status_code == 204
    assert not media_dir.exists()


def test_swing_detail_includes_diagnosis_and_catalog_has_drills(client, video_file):
    profile = client.post("/api/profiles", json={"name": "E", "handedness": "right"}).json()
    session = client.post(f"/api/profiles/{profile['id']}/sessions", json={}).json()
    recording = upload(client, session["id"], video_file)
    assert client.app_state.worker.wait_until_idle(timeout=60)
    swing_id = client.get(f"/api/recordings/{recording['id']}").json()["swings"][0]["id"]

    swing = client.get(f"/api/swings/{swing_id}").json()
    coaching = swing["coaching"]
    assert coaching["source"] == "rules" and coaching["headline"]
    assert any("175 cm" in c for c in coaching["caveats"])  # no height on this profile
    for fault in swing["faults"]:
        assert fault["joints"] and fault["severity"] in {"mild", "moderate", "severe"}

    catalog = client.get("/api/catalog/golf").json()
    assert len(catalog["drills"]) >= 20 and catalog["faults"]
    assert all(d["faults"] for d in catalog["drills"])


def test_reanalyze_keeps_detecting_and_can_change_the_view(client, video_file):
    profile = client.post("/api/profiles", json={"name": "F", "handedness": "right"}).json()
    session = client.post(f"/api/profiles/{profile['id']}/sessions", json={}).json()
    recording_id = upload(client, session["id"], video_file)["id"]
    worker = client.app_state.worker
    assert worker.wait_until_idle(timeout=60)

    # Plain re-analysis must detect the view again, not treat the detected one as user-chosen.
    assert client.post(f"/api/recordings/{recording_id}/reanalyze").status_code == 202
    assert worker.wait_until_idle(timeout=60)
    again = client.get(f"/api/recordings/{recording_id}").json()
    assert again["camera_view"] == "face_on" and again["view_detected"]

    # Choosing a view overrides detection, and the golfer's notes survive re-analysis.
    swing_id = again["swings"][0]["id"]
    client.patch(f"/api/swings/{swing_id}", json={"shot_outcome": "hook", "feel_note": "stuck"})
    response = client.post(f"/api/recordings/{recording_id}/reanalyze", json={"camera_view": "dtl"})
    assert response.status_code == 202
    assert worker.wait_until_idle(timeout=60)
    chosen = client.get(f"/api/recordings/{recording_id}").json()
    assert chosen["camera_view"] == "dtl" and not chosen["view_detected"]
    assert chosen["swings"][0]["shot_outcome"] == "hook" and chosen["swings"][0]["feel_note"] == "stuck"


def test_frame_rate_can_be_set_and_reset(client, video_file):
    profile = client.post("/api/profiles", json={"name": "G", "handedness": "right"}).json()
    session = client.post(f"/api/profiles/{profile['id']}/sessions", json={}).json()
    recording_id = upload(client, session["id"], video_file)["id"]
    worker = client.app_state.worker
    assert worker.wait_until_idle(timeout=60)
    detected = client.get(f"/api/recordings/{recording_id}").json()
    assert detected["slowmo_factor"] == 1.0 and detected["effective_fps"] == detected["video_fps"]

    client.post(f"/api/recordings/{recording_id}/reanalyze", json={"real_fps": 120})
    assert worker.wait_until_idle(timeout=60)
    told = client.get(f"/api/recordings/{recording_id}").json()
    assert told["fps_override"] == 120 and told["effective_fps"] == 120

    client.post(f"/api/recordings/{recording_id}/reanalyze", json={"real_fps": "auto"})
    assert worker.wait_until_idle(timeout=60)
    auto = client.get(f"/api/recordings/{recording_id}").json()
    assert auto["fps_override"] is None and auto["effective_fps"] == auto["video_fps"]


def test_rejects_non_video_upload(client, tmp_path):
    profile = client.post("/api/profiles", json={"name": "A", "handedness": "left"}).json()
    session = client.post(f"/api/profiles/{profile['id']}/sessions", json={}).json()
    text = tmp_path / "notes.txt"
    text.write_text("hello")
    with open(text, "rb") as fh:
        response = client.post(f"/api/sessions/{session['id']}/recordings", files={"file": ("notes.txt", fh)})
    assert response.status_code == 422
    assert client.get(f"/api/sessions/{session['id']}").json()["recordings"] == []


def test_undecodable_video_fails_with_a_message(client, tmp_path):
    profile = client.post("/api/profiles", json={"name": "B", "handedness": "right"}).json()
    session = client.post(f"/api/profiles/{profile['id']}/sessions", json={}).json()
    junk = tmp_path / "broken.mov"
    junk.write_bytes(b"not really a video" * 100)
    recording = upload(client, session["id"], junk)
    assert client.app_state.worker.wait_until_idle(timeout=60)
    recording = client.get(f"/api/recordings/{recording['id']}").json()
    assert recording["status"] == "failed"
    assert "could not read this video" in recording["error"]


def test_duplicate_profile_and_missing_records(client):
    assert client.post("/api/profiles", json={"name": "C", "handedness": "right"}).status_code == 201
    assert client.post("/api/profiles", json={"name": "C", "handedness": "right"}).status_code == 409
    assert client.post("/api/profiles", json={"name": "D", "handedness": "sideways"}).status_code == 422
    assert client.get("/api/swings/999").status_code == 404
    assert client.get("/api/catalog/golf").json()["metrics"]
