-- Derived projections keep historical IDs without foreign keys to removable evidence.
CREATE TABLE daily_recaps (
 id TEXT PRIMARY KEY,
 scope_id TEXT NOT NULL,
 local_date TEXT NOT NULL,
 evidence_fingerprint TEXT NOT NULL,
 evidence_json TEXT NOT NULL,
 generation INTEGER NOT NULL DEFAULT 1,
 status TEXT NOT NULL DEFAULT 'pending',
 title TEXT NOT NULL DEFAULT '',
 summary TEXT NOT NULL DEFAULT '',
 attempts INTEGER NOT NULL DEFAULT 0,
 error TEXT NOT NULL DEFAULT '',
 model_name TEXT NOT NULL DEFAULT '',
 prompt_version TEXT NOT NULL DEFAULT 'daily-recap-v1',
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL,
 UNIQUE(scope_id,local_date)
);
CREATE INDEX idx_daily_recaps_scope_status ON daily_recaps(scope_id,status,local_date);

CREATE TABLE daily_recap_calls (
 id INTEGER PRIMARY KEY,
 recap_id TEXT NOT NULL,
 generation INTEGER NOT NULL,
 attempt INTEGER NOT NULL,
 elapsed_seconds REAL NOT NULL,
 prompt_tokens INTEGER NOT NULL,
 completion_tokens INTEGER NOT NULL,
 prompt_json TEXT NOT NULL,
 raw_output TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE INDEX idx_daily_recap_calls_job ON daily_recap_calls(recap_id,generation,attempt);
