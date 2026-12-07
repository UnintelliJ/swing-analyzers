"""Claude deep analysis (with a fake transport), the Claude Code loop, and teach tapes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, ClassVar

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from swing.api.app import create_app
from swing.coaching.claude_api import ClaudeFailed, ClaudeReply
from swing.coaching.deep import AnalysisFormatError, Catalogue, analysis_schema, to_report
from swing.coaching.prompt import system_prompt
from swing.config import Settings
from swing.domain.coaching import ReportSource
from swing.sports.golf.module import GolfModule
from swing.storage.repositories import Usage
from tests.synthetic import Golfer, golfer_track
from tests.test_api import FakeEstimator, upload

GOLF = GolfModule()
CATALOGUE = Catalogue.of(GOLF)


def valid_payload(**overrides: Any) -> dict[str, Any]:
    payload = {
        "headline": "Your hips slide toward the target instead of turning.",
        "priority": {"fault_key": "slide", "name": "Hip slide", "phase": "P7", "root_cause": "Lower body slides.",
                     "why_it_matters": "It leaves the face open.", "evidence": "Hips moved 20 cm."},
        "observations": [
            {"phase": "P7", "finding": "Hips past the lead foot.", "regions": ["pelvis"], "has_point": True,
             "x": 0.5, "y": 0.6, "severity": "moderate", "confidence": "high"},
            {"phase": "P1", "finding": "Good posture.", "regions": [], "has_point": False, "x": 0, "y": 0,
             "severity": "info", "confidence": "medium"},
        ],
        "rule_verdicts": [{"fault_key": "slide", "verdict": "agree", "note": "Clear in the frames."}],
        "drills": [
            {"drill_key": "stick_outside_lead_hip", "name": "Stick outside the lead hip", "for_fault": "slide",
             "reason": "Instant feedback.", "reps": "10 swings", "steps": [], "feel": ""},
            {"drill_key": "", "name": "Wall bump", "for_fault": "slide", "reason": "Feel the turn.", "reps": "5",
             "steps": ["Stand with your lead hip near a wall.", "Turn so the hip moves back, not into the wall."],
             "feel": "Hip pocket goes back."},
        ],
        "practice_plan": ["Ten rehearsals, then ten balls."],
        "strengths": ["Good tempo."],
        "film_next": [],
        "caveats": [],
    }
    payload.update(overrides)
    return payload


class FakeClaude:
    """Stands in for the API: returns a canned analysis and records what it was sent."""

    calls: ClassVar[list[dict[str, Any]]] = []
    reply: str | Exception = json.dumps(valid_payload())

    def complete(self, system: str, content: list[dict[str, Any]], schema: dict[str, Any]) -> ClaudeReply:
        FakeClaude.calls.append({"system": system, "content": content, "schema": schema})
        if isinstance(FakeClaude.reply, Exception):
            raise FakeClaude.reply
        return ClaudeReply(FakeClaude.reply, "claude-opus-5-5", Usage(12000, 3000, 0.11))


@pytest.fixture(autouse=True)
def reset_fake():
    FakeClaude.calls = []
    FakeClaude.reply = json.dumps(valid_payload())


@pytest.fixture
def video_file(tmp_path) -> Path:
    # Big enough that teach-tape text renders at a sensible size.
    frames = golfer_track(Golfer(), fps=30).frame_count
    path = tmp_path / "swing.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (180, 320))
    for i in range(frames):
        writer.write(np.full((320, 180, 3), 40 + i % 100, dtype=np.uint8))
    writer.release()
    return path


def make_client(tmp_path, credentials: bool = True) -> TestClient:
    settings = Settings(data_dir=tmp_path / "data", model_path=tmp_path / "unused.task")
    app = create_app(settings, FakeEstimator, claude_transport=FakeClaude, has_credentials=lambda: credentials)
    client = TestClient(app)
    client.app_state = app.state
    return client


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as c:
        yield c


def analyzed_swing(client, video_file) -> int:
    profile = client.post("/api/profiles", json={"name": "Owen", "handedness": "right"}).json()
    session = client.post(f"/api/profiles/{profile['id']}/sessions", json={}).json()
    recording = upload(client, session["id"], video_file, club="7 iron")
    assert client.app_state.worker.wait_until_idle(timeout=60)
    return client.get(f"/api/recordings/{recording['id']}").json()["swings"][0]["id"]


def wait_for_report(client, swing_id: int) -> dict:
    client.app_state.services.claude_pool.submit(lambda: None).result(timeout=60)  # drain the pool
    for _ in range(50):
        reports = client.get(f"/api/swings/{swing_id}/reports").json()
        if reports and reports[0]["status"] != "running":
            return reports[0]
    raise AssertionError("report never finished")


# --- the contract ------------------------------------------------------------------


def test_schema_is_strict_everywhere():
    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert sorted(node["required"]) == sorted(node["properties"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(analysis_schema(CATALOGUE))


def test_valid_payload_converts():
    report = to_report(valid_payload(), CATALOGUE, ReportSource.CLAUDE_CODE)
    assert report.priority_fault == "slide" and report.root_cause == "Lower body slides."
    assert report.observations[0].point == (0.5, 0.6) and report.observations[1].point is None
    assert report.drills[0].drill_key == "stick_outside_lead_hip"
    assert report.drills[1].custom is not None and len(report.drills[1].custom.steps) == 2


@pytest.mark.parametrize(("change", "message"), [
    ({"priority": {**valid_payload()["priority"], "fault_key": "banana"}}, "priority.fault_key"),
    ({"priority": {**valid_payload()["priority"], "phase": "P11"}}, "priority.phase"),
    ({"drills": [{**valid_payload()["drills"][0], "drill_key": "nope"}]}, "drills.0.drill_key"),
    ({"drills": [{**valid_payload()["drills"][1], "steps": []}]}, "needs steps"),
    ({"observations": [{**valid_payload()["observations"][0], "x": 1.5}]}, "between 0 and 1"),
    ({"surprise": "field"}, "surprise"),
])
def test_invalid_payloads_say_what_to_fix(change, message):
    with pytest.raises(AnalysisFormatError, match=message):
        to_report(valid_payload(**change), CATALOGUE, ReportSource.CLAUDE_CODE)


def test_system_prompt_is_stable_for_caching():
    assert system_prompt(GOLF) == system_prompt(GolfModule())
    assert "early_extension" in system_prompt(GOLF) and "butt_to_wall" in system_prompt(GOLF)


# --- in-app deep analysis ---------------------------------------------------------------


def test_deep_analysis_runs_and_is_stored(client, video_file):
    swing_id = analyzed_swing(client, video_file)
    started = client.post(f"/api/swings/{swing_id}/reports/claude")
    assert started.status_code == 202
    report = wait_for_report(client, swing_id)
    assert report["status"] == "done", report["error"]
    assert report["cost_usd"] == 0.11 and report["model"] == "claude-opus-5-5"
    coaching = report["coaching"]
    assert coaching["priority_fault"] == "slide" and coaching["root_cause"]
    assert coaching["observations"][0]["phase_frame"] is not None and coaching["observations"][0]["joints"]
    assert any(d["custom"] for d in coaching["drills"])

    # What Claude was sent: facts first, then labelled key frames, and no golfer name.
    content = FakeClaude.calls[0]["content"]
    assert content[0]["type"] == "text" and "Owen" not in content[0]["text"]
    images = [b for b in content if b["type"] == "image"]
    assert images and images[0]["source"]["media_type"] == "image/jpeg"


def test_bad_claude_output_fails_with_a_message(client, video_file):
    swing_id = analyzed_swing(client, video_file)
    FakeClaude.reply = json.dumps(valid_payload(drills=[]))
    client.post(f"/api/swings/{swing_id}/reports/claude")
    assert "drills" in wait_for_report(client, swing_id)["error"]


def test_api_errors_are_recorded(client, video_file):
    swing_id = analyzed_swing(client, video_file)
    FakeClaude.reply = ClaudeFailed("Rate limited by the Anthropic API. Try again in a minute.")
    client.post(f"/api/swings/{swing_id}/reports/claude")
    assert wait_for_report(client, swing_id)["error"].startswith("Rate limited")


def test_no_credentials_explains_how_to_set_them_up(tmp_path, video_file):
    with make_client(tmp_path, credentials=False) as c:
        swing_id = analyzed_swing(c, video_file)
        response = c.post(f"/api/swings/{swing_id}/reports/claude")
        assert response.status_code == 503 and "ant auth login" in response.json()["detail"]
        assert c.get("/api/claude/status").json()["available"] is False
        assert c.get(f"/api/swings/{swing_id}/reports").json() == []


# --- Claude Code loop ----------------------------------------------------------------------


def test_export_then_import_round_trip(client, video_file):
    swing_id = analyzed_swing(client, video_file)
    exported = client.post(f"/api/swings/{swing_id}/reports/export").json()
    directory = Path(exported["directory"])
    assert exported["command"] == f"/analyze-swing {swing_id}"
    for name in ("bundle.json", "instructions.md", "analysis.schema.json"):
        assert (directory / name).is_file(), name
    assert list((directory / "frames").glob("P*.jpg"))
    facts = json.loads((directory / "bundle.json").read_text())
    assert facts["swing"]["club"] == "7 iron" and facts["measurements"]

    assert client.post(f"/api/swings/{swing_id}/reports/import").status_code == 404  # nothing written yet
    Path(exported["analysis_file"]).write_text(json.dumps(valid_payload(caveats=["x"] * 9)))
    assert client.post(f"/api/swings/{swing_id}/reports/import").status_code == 422  # too many caveats
    Path(exported["analysis_file"]).write_text(json.dumps(valid_payload()))
    imported = client.post(f"/api/swings/{swing_id}/reports/import")
    assert imported.status_code == 201
    assert imported.json()["source"] == "claude_code" and imported.json()["coaching"]["headline"]


def test_reports_survive_reanalysis(client, video_file):
    swing_id = analyzed_swing(client, video_file)
    exported = client.post(f"/api/swings/{swing_id}/reports/export").json()
    Path(exported["analysis_file"]).write_text(json.dumps(valid_payload()))
    client.post(f"/api/swings/{swing_id}/reports/import")
    recording_id = client.get(f"/api/swings/{swing_id}").json()["recording"]["id"]
    client.post(f"/api/recordings/{recording_id}/reanalyze")
    assert client.app_state.worker.wait_until_idle(timeout=60)
    assert client.get(f"/api/recordings/{recording_id}").json()["swings"][0]["id"] == swing_id
    assert len(client.get(f"/api/swings/{swing_id}/reports").json()) == 1


# --- teach tapes ----------------------------------------------------------------------------


def test_teach_tape_renders_and_downloads(client, video_file):
    swing_id = analyzed_swing(client, video_file)
    tape = client.post(f"/api/swings/{swing_id}/teach-tape", json={})
    assert tape.status_code == 200, tape.text
    info = tape.json()
    assert info["filename"].endswith(".mp4") and info["duration_s"] > 10 and info["size_bytes"] > 0
    download = client.get(info["url"])
    assert download.status_code == 200 and download.headers["content-type"] == "video/mp4"


def test_teach_tape_from_a_claude_report(client, video_file):
    swing_id = analyzed_swing(client, video_file)
    client.post(f"/api/swings/{swing_id}/reports/claude")
    report = wait_for_report(client, swing_id)
    tape = client.post(f"/api/swings/{swing_id}/teach-tape", json={"report_id": report["id"]})
    assert tape.status_code == 200, tape.text


def test_tape_downloads_cant_escape_their_folder(client):
    assert client.get("/api/teach-tapes/..%2F..%2Fswings.db").status_code == 404
    # Never reaches the reveal handler (404 from it, or 405 when routing can't match it at all).
    assert client.post("/api/teach-tapes/..%2Fswings.db/reveal").status_code in (404, 405)
    assert client.post("/api/teach-tapes/nothing-here.mp4/reveal").status_code == 404
