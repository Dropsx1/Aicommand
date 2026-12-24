PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    last_name TEXT,
    first_sub1 TEXT NOT NULL DEFAULT 'organic',
    last_sub1 TEXT NOT NULL DEFAULT 'organic',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS join_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    invite_link_name TEXT,
    sub1 TEXT NOT NULL DEFAULT 'join_req',
    approved INTEGER NOT NULL DEFAULT 0,
    dm_status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS funnel_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    sub1 TEXT NOT NULL DEFAULT 'organic',
    sub2 TEXT,
    sub3 TEXT,
    readiness TEXT,
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    step1_at TEXT,
    step2_at TEXT,
    step3_at TEXT,
    reveal_sent_at TEXT,
    clicked_at TEXT,
    click_variant TEXT,
    recovery_sent_at TEXT,
    recovery_status TEXT,
    recovery_clicked_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS click_tokens (
    token TEXT PRIMARY KEY,
    session_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    sub1 TEXT NOT NULL,
    sub2 TEXT,
    sub3 TEXT,
    sub4 TEXT NOT NULL,
    variant TEXT,
    destination_url TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    clicked_at TEXT,
    click_count INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (session_id) REFERENCES funnel_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS click_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT,
    session_id INTEGER,
    user_id INTEGER,
    route TEXT NOT NULL,
    sub1 TEXT NOT NULL,
    sub2 TEXT,
    sub3 TEXT,
    sub4 TEXT,
    variant TEXT NOT NULL,
    destination_url TEXT NOT NULL,
    user_agent TEXT,
    clicked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_sessions_user_started
    ON funnel_sessions(user_id, started_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_sessions_sub1_started
    ON funnel_sessions(sub1, started_at);

CREATE INDEX IF NOT EXISTS idx_sessions_recovery
    ON funnel_sessions(step3_at, clicked_at, recovery_sent_at, recovery_status);

CREATE INDEX IF NOT EXISTS idx_tokens_session
    ON click_tokens(session_id);

CREATE INDEX IF NOT EXISTS idx_click_events_sub1_time
    ON click_events(sub1, clicked_at);

CREATE INDEX IF NOT EXISTS idx_join_requests_time
    ON join_requests(created_at);
