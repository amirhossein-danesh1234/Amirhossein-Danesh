-- Version 1. This file is applied as one transaction by performance.migrate.
CREATE TABLE IF NOT EXISTS work_items (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('project','phase','work_package','task')),
    parent_id TEXT REFERENCES work_items(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    fields TEXT NOT NULL CHECK(json_valid(fields))
);
CREATE INDEX IF NOT EXISTS work_items_parent ON work_items(parent_id);
CREATE TABLE IF NOT EXISTS session_work (
    session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    work_id TEXT NOT NULL REFERENCES work_items(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS checkins (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('daily','pre','post')),
    day TEXT NOT NULL,
    occurred_at INTEGER,
    session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
    fields TEXT NOT NULL CHECK(json_valid(fields)),
    CHECK((kind='daily' AND session_id IS NULL) OR (kind!='daily' AND session_id IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS checkins_daily ON checkins(day) WHERE kind='daily';
CREATE UNIQUE INDEX IF NOT EXISTS checkins_session ON checkins(session_id,kind) WHERE session_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS event_categories (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE
);
CREATE TABLE IF NOT EXISTS context_events (
    id TEXT PRIMARY KEY,
    category_id TEXT NOT NULL REFERENCES event_categories(id) ON DELETE RESTRICT,
    occurred_at INTEGER NOT NULL,
    fields TEXT NOT NULL CHECK(json_valid(fields))
);
CREATE INDEX IF NOT EXISTS context_events_time ON context_events(occurred_at);
CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    work_id TEXT REFERENCES work_items(id) ON DELETE SET NULL,
    day TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    fields TEXT NOT NULL CHECK(json_valid(fields))
);
