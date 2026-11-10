-- Migration 001: Add UserAccounts authentication table and lookup indexes
-- Prestige Fitness Authentication System

CREATE TABLE IF NOT EXISTS UserAccounts (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK(length(trim(username)) >= 3),
    email TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK(length(trim(email)) > 0),
    password_hash TEXT NOT NULL CHECK(length(password_hash) > 0),
    role TEXT NOT NULL CHECK(role IN ('admin', 'staff', 'user')),
    staff_id INTEGER REFERENCES Staff(staff_id) ON DELETE SET NULL,
    member_id INTEGER REFERENCES Members(member_id) ON DELETE SET NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
    created_at TEXT NOT NULL CHECK(length(trim(created_at)) > 0),
    last_login_at TEXT,
    CHECK((role IN ('admin', 'staff') AND member_id IS NULL) OR (role = 'user' AND staff_id IS NULL))
);

CREATE INDEX IF NOT EXISTS idx_user_accounts_email ON UserAccounts(email);
CREATE INDEX IF NOT EXISTS idx_user_accounts_username ON UserAccounts(username);
CREATE INDEX IF NOT EXISTS idx_user_accounts_staff ON UserAccounts(staff_id);
CREATE INDEX IF NOT EXISTS idx_user_accounts_member ON UserAccounts(member_id);
