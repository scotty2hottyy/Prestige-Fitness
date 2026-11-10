-- Migration 002: Add must_change_password flag to UserAccounts
-- Supports temporary passwords and mandatory first-login password changes.

ALTER TABLE UserAccounts ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0 CHECK(must_change_password IN (0, 1));
