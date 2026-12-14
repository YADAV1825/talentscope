-- Run once as the backend database owner. Neither schema belongs in the Data API.
CREATE SCHEMA IF NOT EXISTS talent;
CREATE SCHEMA IF NOT EXISTS talent_graph;
REVOKE ALL ON SCHEMA talent, talent_graph FROM PUBLIC;

-- Checkpoints and the preference store have their own migrations. Only this compact
-- projection is needed to list analyses without deserializing private graph state.
CREATE TABLE IF NOT EXISTS talent.runs (
    id uuid PRIMARY KEY,
    owner_key text NOT NULL,
    request_id uuid NOT NULL,
    created timestamptz NOT NULL,
    snapshot jsonb NOT NULL,
    UNIQUE(owner_key, request_id)
);
CREATE INDEX IF NOT EXISTS runs_history ON talent.runs(owner_key, created DESC);
CREATE INDEX IF NOT EXISTS runs_retention ON talent.runs(created);
-- No browser role may read rows directly. The server uses the owning role and
-- checks the verified owner for each operation, including individual exports.
ALTER TABLE talent.runs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON talent.runs FROM PUBLIC;
