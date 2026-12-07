-- Claude's deep analyses of a swing (rule-based reports are derived on read and
-- never stored). A report is 'running' while Claude works, then 'done' with the
-- validated JSON payload, or 'failed' with an error.
CREATE TABLE coaching_report (
    id             INTEGER PRIMARY KEY,
    swing_id       INTEGER NOT NULL REFERENCES swing (id) ON DELETE CASCADE,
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
    CONSTRAINT report_source_valid CHECK (source IN ('claude_api', 'claude_code')),
    CONSTRAINT report_status_valid CHECK (status IN ('running', 'done', 'failed')),
    CONSTRAINT report_done_has_payload CHECK (status <> 'done' OR payload_json IS NOT NULL),
    CONSTRAINT report_failed_has_error CHECK (status <> 'failed' OR error IS NOT NULL),
    CONSTRAINT report_cost_nonnegative CHECK (cost_usd IS NULL OR cost_usd >= 0)
) STRICT;

-- A swing's reports, newest first.
CREATE INDEX coaching_report_by_swing ON coaching_report (swing_id, created_at);
