-- Profiles, practice sessions, recordings (uploaded videos) and the swings
-- found in them, with each swing's phase markers and metric values.
-- Integrity lives in the schema: every enum column has a named CHECK.

CREATE TABLE profile (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    handedness    TEXT NOT NULL,
    height_cm     REAL,
    handicap      REAL,
    typical_miss  TEXT,
    goals         TEXT,
    created_at    TEXT NOT NULL,
    CONSTRAINT profile_name_unique UNIQUE (name),
    CONSTRAINT profile_handedness_valid CHECK (handedness IN ('right', 'left')),
    CONSTRAINT profile_height_range CHECK (height_cm IS NULL OR height_cm BETWEEN 80 AND 250),
    CONSTRAINT profile_handicap_range CHECK (handicap IS NULL OR handicap BETWEEN -10 AND 54)
) STRICT;

CREATE TABLE practice_session (
    id          INTEGER PRIMARY KEY,
    profile_id  INTEGER NOT NULL REFERENCES profile (id) ON DELETE CASCADE,
    sport       TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    location    TEXT,
    notes       TEXT,
    CONSTRAINT session_sport_valid CHECK (sport IN ('golf', 'hockey'))
) STRICT;

-- History lists: a profile's sessions, newest first.
CREATE INDEX practice_session_by_profile ON practice_session (profile_id, started_at);

CREATE TABLE recording (
    id             INTEGER PRIMARY KEY,
    session_id     INTEGER NOT NULL REFERENCES practice_session (id) ON DELETE CASCADE,
    camera_view    TEXT,     -- NULL until detected, when the user chose "auto"
    view_detected  INTEGER NOT NULL DEFAULT 0,
    club           TEXT,
    fps_override   REAL,     -- real-time fps for slow-mo clips exported at normal speed
    original_name  TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending',
    error          TEXT,
    fps            REAL,     -- the normalized video file's own fps (used for seeking)
    frame_count    INTEGER,
    width          INTEGER,
    height         INTEGER,
    created_at     TEXT NOT NULL,
    analyzed_at    TEXT,
    CONSTRAINT recording_view_valid CHECK (camera_view IS NULL OR camera_view IN ('face_on', 'dtl')),
    CONSTRAINT recording_view_detected_bool CHECK (view_detected IN (0, 1)),
    CONSTRAINT recording_status_valid CHECK (status IN ('pending', 'processing', 'analyzed', 'failed')),
    CONSTRAINT recording_analyzed_has_view CHECK (status <> 'analyzed' OR camera_view IS NOT NULL),
    CONSTRAINT recording_failed_has_error CHECK (status <> 'failed' OR error IS NOT NULL),
    CONSTRAINT recording_fps_positive CHECK (fps IS NULL OR fps > 0),
    CONSTRAINT recording_fps_override_range CHECK (fps_override IS NULL OR fps_override BETWEEN 1 AND 2000)
) STRICT;

CREATE INDEX recording_by_session ON recording (session_id);
-- The worker looks up pending recordings at startup.
CREATE INDEX recording_by_status ON recording (status);

CREATE TABLE swing (
    id                INTEGER PRIMARY KEY,
    recording_id      INTEGER NOT NULL REFERENCES recording (id) ON DELETE CASCADE,
    swing_index       INTEGER NOT NULL,
    start_frame       INTEGER NOT NULL,
    end_frame         INTEGER NOT NULL,   -- exclusive
    phase_confidence  REAL NOT NULL,
    shot_outcome      TEXT,
    feel_note         TEXT,
    CONSTRAINT swing_index_unique UNIQUE (recording_id, swing_index),
    CONSTRAINT swing_range_valid CHECK (start_frame >= 0 AND end_frame > start_frame),
    CONSTRAINT swing_confidence_range CHECK (phase_confidence BETWEEN 0 AND 1),
    CONSTRAINT swing_outcome_valid CHECK (shot_outcome IS NULL OR shot_outcome IN
        ('good', 'slice', 'hook', 'push', 'pull', 'fat', 'thin', 'top', 'shank', 'whiff'))
) STRICT;

CREATE TABLE phase_marker (
    swing_id     INTEGER NOT NULL REFERENCES swing (id) ON DELETE CASCADE,
    phase        TEXT NOT NULL,
    frame_index  INTEGER NOT NULL,      -- recording frame
    PRIMARY KEY (swing_id, phase),
    CONSTRAINT phase_frame_nonnegative CHECK (frame_index >= 0)
) STRICT, WITHOUT ROWID;

CREATE TABLE metric_value (
    swing_id    INTEGER NOT NULL REFERENCES swing (id) ON DELETE CASCADE,
    metric_key  TEXT NOT NULL,
    value       REAL NOT NULL,
    confidence  REAL NOT NULL,
    PRIMARY KEY (swing_id, metric_key),
    CONSTRAINT metric_confidence_range CHECK (confidence BETWEEN 0 AND 1)
) STRICT, WITHOUT ROWID;

-- Trend charts: one metric across many swings.
CREATE INDEX metric_by_key ON metric_value (metric_key, swing_id);
