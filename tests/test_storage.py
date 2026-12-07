"""Schema integrity and repository behaviour against a real SQLite file."""

from __future__ import annotations

import sqlite3

import pytest

from swing.domain.body import Handedness
from swing.domain.records import CaptureSettings, ProfileDraft, RecordingStatus, ShotOutcome, Sport
from swing.storage.db import Database
from swing.storage.repositories import (
    ConflictError,
    ProfileRepository,
    RecordingRepository,
    SessionRepository,
    SwingRepository,
)


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(tmp_path / "test.db")
    database.migrate()
    return database


def make_recording(db: Database) -> int:
    with db.transaction(write=True) as c:
        profile = ProfileRepository(c).add(ProfileDraft("Owen", Handedness.RIGHT))
        session = SessionRepository(c).add(profile.id, Sport.GOLF, None, None)
        return RecordingRepository(c).add(session.id, CaptureSettings(None), "swing.mov").id


def test_migrate_is_idempotent(db):
    from swing.storage.db import _MIGRATIONS
    latest = len(list(_MIGRATIONS.glob("*.sql")))
    assert db.migrate() == latest
    assert db.migrate() == latest


def test_existing_recordings_default_to_real_time(db):
    recording_id = make_recording(db)
    with db.transaction() as c:
        assert RecordingRepository(c).get(recording_id).slowmo_factor == 1.0


def test_duplicate_profile_name_is_a_conflict(db):
    with db.transaction(write=True) as c:
        ProfileRepository(c).add(ProfileDraft("Owen", Handedness.RIGHT))
    with pytest.raises(ConflictError), db.transaction(write=True) as c:
        ProfileRepository(c).add(ProfileDraft("Owen", Handedness.LEFT))


def test_schema_rejects_invalid_values_even_without_the_app(db):
    with pytest.raises(sqlite3.IntegrityError, match="profile_handedness_valid"), db.transaction(write=True) as c:
        c.execute("INSERT INTO profile (name, handedness, created_at) VALUES ('X', 'ambi', 'now')")


def test_every_shot_outcome_is_allowed_by_the_schema(db):
    recording_id = make_recording(db)
    with db.transaction(write=True) as c:
        c.execute("INSERT INTO swing (recording_id, swing_index, start_frame, end_frame, phase_confidence) "
                  "VALUES (?, 0, 0, 10, 1.0)", (recording_id,))
        swing_id = c.execute("SELECT id FROM swing").fetchone()[0]
        for outcome in ShotOutcome:
            assert SwingRepository(c).update_notes(swing_id, outcome, None)


def test_claim_is_atomic_check_then_act(db):
    recording_id = make_recording(db)
    with db.transaction(write=True) as c:
        assert RecordingRepository(c).claim(recording_id)
        assert not RecordingRepository(c).claim(recording_id)  # already processing


def test_interrupted_recordings_are_requeued(db):
    recording_id = make_recording(db)
    with db.transaction(write=True) as c:
        RecordingRepository(c).claim(recording_id)
    with db.transaction(write=True) as c:
        assert RecordingRepository(c).recover_interrupted() == [recording_id]
        assert RecordingRepository(c).get(recording_id).status is RecordingStatus.PENDING


def test_deleting_a_profile_cascades(db):
    recording_id = make_recording(db)
    with db.transaction(write=True) as c:
        profile_id = c.execute("SELECT id FROM profile").fetchone()[0]
        assert ProfileRepository(c).delete(profile_id)
        assert RecordingRepository(c).get(recording_id) is None
        assert c.execute("SELECT COUNT(*) FROM practice_session").fetchone()[0] == 0


def test_failed_transaction_rolls_back(db):
    with pytest.raises(RuntimeError), db.transaction(write=True) as c:
        ProfileRepository(c).add(ProfileDraft("Ghost", Handedness.RIGHT))
        raise RuntimeError("boom")
    with db.transaction() as c:
        assert ProfileRepository(c).list() == []
