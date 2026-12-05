PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    actual INTEGER NOT NULL,
    context TEXT NOT NULL,
    segments TEXT NOT NULL,
    planned INTEGER,
    revision INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active ON sessions((1))
    WHERE status IN ('running','paused','review');
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS categories (
    name TEXT PRIMARY KEY, area TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL);
