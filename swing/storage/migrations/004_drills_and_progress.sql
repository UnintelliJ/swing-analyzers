-- Drills a golfer is working on, each practice of them, and Claude's
-- reviews of a golfer's progress across sessions.

CREATE TABLE drill_assignment (
    id           INTEGER PRIMARY KEY,
    profile_id   INTEGER NOT NULL REFERENCES profile (id) ON DELETE CASCADE,
    drill_key    TEXT,      -- a library drill...
    custom_json  TEXT,      -- ...or a frozen copy of a custom drill Claude wrote
    fault_key    TEXT,      -- what it's meant to fix, when known
    report_id    INTEGER REFERENCES coaching_report (id) ON DELETE SET NULL,
    status       TEXT NOT NULL DEFAULT 'active',
    note         TEXT,
    assigned_at  TEXT NOT NULL,
    closed_at    TEXT,
    CONSTRAINT assignment_one_drill CHECK ((drill_key IS NULL) <> (custom_json IS NULL)),
    CONSTRAINT assignment_status_valid CHECK (status IN ('active', 'done', 'dropped')),
    CONSTRAINT assignment_closed_has_date CHECK (status = 'active' OR closed_at IS NOT NULL)
) STRICT;

CREATE INDEX drill_assignment_by_profile ON drill_assignment (profile_id, status);
-- The same library drill can't be active twice for one golfer.
CREATE UNIQUE INDEX drill_assignment_one_active
    ON drill_assignment (profile_id, drill_key) WHERE status = 'active' AND drill_key IS NOT NULL;

CREATE TABLE drill_practice (
    id             INTEGER PRIMARY KEY,
    assignment_id  INTEGER NOT NULL REFERENCES drill_assignment (id) ON DELETE CASCADE,
    practiced_at   TEXT NOT NULL,
    note           TEXT
) STRICT;

CREATE INDEX drill_practice_by_assignment ON drill_practice (assignment_id, practiced_at);

CREATE TABLE progress_review (
    id             INTEGER PRIMARY KEY,
    profile_id     INTEGER NOT NULL REFERENCES profile (id) ON DELETE CASCADE,
    source         TEXT NOT NULL,
    status         TEXT NOT NULL,
    error          TEXT,
    model          TEXT,
    payload_json   TEXT,
    input_tokens   INTEGER,
    output_tokens  INTEGER,
    cost_usd       REAL,
    created_at     TEXT NOT NULL,
    finished_at    TEXT,
    CONSTRAINT review_source_valid CHECK (source IN ('claude_api', 'claude_code')),
    CONSTRAINT review_status_valid CHECK (status IN ('running', 'done', 'failed')),
    CONSTRAINT review_done_has_payload CHECK (status <> 'done' OR payload_json IS NOT NULL),
    CONSTRAINT review_failed_has_error CHECK (status <> 'failed' OR error IS NOT NULL),
    CONSTRAINT review_cost_nonnegative CHECK (cost_usd IS NULL OR cost_usd >= 0)
) STRICT;

CREATE INDEX progress_review_by_profile ON progress_review (profile_id, created_at);
