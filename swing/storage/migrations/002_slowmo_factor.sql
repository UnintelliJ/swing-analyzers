-- How much a slowed-down export was slowed (real fps / file fps), as detected
-- by analysis. 1 = real time. The effective (real-time) frame rate is
-- fps_override when the user set one, otherwise fps * slowmo_factor.
ALTER TABLE recording ADD COLUMN slowmo_factor REAL NOT NULL DEFAULT 1
    CONSTRAINT recording_slowmo_factor_valid CHECK (slowmo_factor >= 1);
