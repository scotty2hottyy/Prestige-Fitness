-- Prestige Fitness SQLite schema. Enable FK enforcement for EACH connection.
PRAGMA foreign_keys=ON;
CREATE TABLE Members (
 member_id INTEGER PRIMARY KEY, first_name TEXT NOT NULL CHECK(length(trim(first_name))>0),
 last_name TEXT NOT NULL CHECK(length(trim(last_name))>0),
 date_of_birth TEXT NOT NULL CHECK(date_of_birth GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 email TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK(length(trim(email))>0),
 phone TEXT, street_address TEXT, city TEXT, state TEXT, postal_code TEXT,
 emergency_contact_name TEXT, emergency_contact_phone TEXT,
 registered_at TEXT NOT NULL CHECK(length(trim(registered_at))>0),
 profile_status TEXT NOT NULL DEFAULT 'active' CHECK(profile_status IN ('active','inactive'))
);
CREATE TABLE MembershipPlans (
 plan_id INTEGER PRIMARY KEY, plan_name TEXT NOT NULL UNIQUE CHECK(length(trim(plan_name))>0),
 description TEXT, plan_category TEXT NOT NULL CHECK(plan_category IN ('individual','family')),
 monthly_price_cents INTEGER NOT NULL CHECK(typeof(monthly_price_cents)='integer' AND monthly_price_cents>=0),
 annual_price_cents INTEGER NOT NULL CHECK(typeof(annual_price_cents)='integer' AND annual_price_cents>=0),
 max_members INTEGER NOT NULL CHECK(typeof(max_members)='integer' AND max_members>=1),
 signup_commission_cents INTEGER NOT NULL CHECK(typeof(signup_commission_cents)='integer' AND signup_commission_cents>=0),
 is_available INTEGER NOT NULL DEFAULT 1 CHECK(is_available IN (0,1)),
 CHECK(plan_category<>'individual' OR max_members=1)
);
CREATE TABLE Staff (
 staff_id INTEGER PRIMARY KEY, first_name TEXT NOT NULL CHECK(length(trim(first_name))>0),
 last_name TEXT NOT NULL CHECK(length(trim(last_name))>0),
 email TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK(length(trim(email))>0),
 role TEXT NOT NULL CHECK(role IN ('manager','front_desk')),
 employment_status TEXT NOT NULL DEFAULT 'active' CHECK(employment_status IN ('active','inactive'))
);
CREATE TABLE Subscriptions (
 subscription_id INTEGER PRIMARY KEY,
 plan_id INTEGER NOT NULL REFERENCES MembershipPlans(plan_id) ON DELETE RESTRICT,
 primary_member_id INTEGER NOT NULL REFERENCES Members(member_id) ON DELETE RESTRICT,
 signup_staff_id INTEGER NOT NULL REFERENCES Staff(staff_id) ON DELETE RESTRICT,
 start_date TEXT NOT NULL CHECK(start_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 end_date TEXT CHECK(end_date IS NULL OR end_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 paid_through_date TEXT CHECK(paid_through_date IS NULL OR paid_through_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 next_billing_date TEXT CHECK(next_billing_date IS NULL OR next_billing_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 billing_frequency TEXT NOT NULL CHECK(billing_frequency IN ('monthly','annual')),
 agreed_price_cents INTEGER NOT NULL CHECK(typeof(agreed_price_cents)='integer' AND agreed_price_cents>=0),
 subscription_status TEXT NOT NULL DEFAULT 'pending' CHECK(subscription_status IN ('pending','active','suspended','canceled','expired')),
 auto_renew INTEGER NOT NULL DEFAULT 1 CHECK(auto_renew IN (0,1)),
 pending_plan_id INTEGER REFERENCES MembershipPlans(plan_id) ON DELETE RESTRICT,
 pending_plan_effective_date TEXT CHECK(pending_plan_effective_date IS NULL OR pending_plan_effective_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 created_at TEXT NOT NULL CHECK(length(trim(created_at))>0),
 CHECK(end_date IS NULL OR end_date>=start_date),
 CHECK((pending_plan_id IS NULL)=(pending_plan_effective_date IS NULL))
);
CREATE TABLE SubscriptionMembers (
 subscription_member_id INTEGER PRIMARY KEY,
 subscription_id INTEGER NOT NULL REFERENCES Subscriptions(subscription_id) ON DELETE RESTRICT,
 member_id INTEGER NOT NULL REFERENCES Members(member_id) ON DELETE RESTRICT,
 family_relationship TEXT CHECK(family_relationship IS NULL OR family_relationship IN ('self','spouse','child','other')),
 joined_date TEXT NOT NULL CHECK(joined_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 left_date TEXT CHECK(left_date IS NULL OR left_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 CHECK(left_date IS NULL OR left_date>=joined_date)
);
CREATE UNIQUE INDEX uq_open_subscription_member ON SubscriptionMembers(subscription_id,member_id) WHERE left_date IS NULL;
CREATE TABLE Invoices (
 invoice_id INTEGER PRIMARY KEY,
 subscription_id INTEGER NOT NULL REFERENCES Subscriptions(subscription_id) ON DELETE RESTRICT,
 billing_period_start TEXT NOT NULL CHECK(billing_period_start GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 billing_period_end TEXT NOT NULL CHECK(billing_period_end GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 issued_date TEXT NOT NULL CHECK(issued_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 due_date TEXT NOT NULL CHECK(due_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 total_cents INTEGER NOT NULL CHECK(typeof(total_cents)='integer' AND total_cents>=0),
 is_voided INTEGER NOT NULL DEFAULT 0 CHECK(is_voided IN (0,1)),
 created_at TEXT NOT NULL CHECK(length(trim(created_at))>0),
 UNIQUE(subscription_id,billing_period_start,billing_period_end),
 CHECK(billing_period_end>=billing_period_start), CHECK(due_date>=issued_date)
);
CREATE TABLE Payments (
 payment_id INTEGER PRIMARY KEY,
 invoice_id INTEGER NOT NULL REFERENCES Invoices(invoice_id) ON DELETE RESTRICT,
 recorded_by_staff_id INTEGER NOT NULL REFERENCES Staff(staff_id) ON DELETE RESTRICT,
 payment_at TEXT NOT NULL CHECK(length(trim(payment_at))>0),
 amount_cents INTEGER NOT NULL CHECK(typeof(amount_cents)='integer' AND amount_cents>0),
 payment_method TEXT NOT NULL CHECK(payment_method IN ('cash','card','bank_transfer')),
 transaction_reference TEXT UNIQUE,
 payment_result TEXT NOT NULL CHECK(payment_result IN ('success','failure'))
);
CREATE TABLE Commissions (
 commission_id INTEGER PRIMARY KEY,
 subscription_id INTEGER NOT NULL UNIQUE REFERENCES Subscriptions(subscription_id) ON DELETE RESTRICT,
 staff_id INTEGER NOT NULL REFERENCES Staff(staff_id) ON DELETE RESTRICT,
 amount_cents INTEGER NOT NULL CHECK(typeof(amount_cents)='integer' AND amount_cents>=0),
 commission_status TEXT NOT NULL DEFAULT 'pending' CHECK(commission_status IN ('pending','earned','paid','voided')),
 created_at TEXT NOT NULL CHECK(length(trim(created_at))>0),
 earned_at TEXT, paid_at TEXT,
 CHECK(commission_status NOT IN ('earned','paid') OR earned_at IS NOT NULL),
 CHECK(commission_status<>'paid' OR paid_at IS NOT NULL)
);
CREATE TABLE MembershipRequests (
 request_id INTEGER PRIMARY KEY,
 subscription_id INTEGER NOT NULL REFERENCES Subscriptions(subscription_id) ON DELETE RESTRICT,
 requested_by_member_id INTEGER NOT NULL REFERENCES Members(member_id) ON DELETE RESTRICT,
 request_type TEXT NOT NULL CHECK(request_type IN ('upgrade','downgrade','cancellation')),
 requested_plan_id INTEGER REFERENCES MembershipPlans(plan_id) ON DELETE RESTRICT,
 reason TEXT, request_status TEXT NOT NULL DEFAULT 'pending' CHECK(request_status IN ('pending','approved','rejected')),
 submitted_at TEXT NOT NULL CHECK(length(trim(submitted_at))>0),
 reviewed_by_staff_id INTEGER REFERENCES Staff(staff_id) ON DELETE RESTRICT,
 reviewed_at TEXT,
 effective_date TEXT CHECK(effective_date IS NULL OR effective_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
 CHECK((request_type='cancellation' AND requested_plan_id IS NULL) OR (request_type IN ('upgrade','downgrade') AND requested_plan_id IS NOT NULL)),
 CHECK((request_status='pending' AND reviewed_by_staff_id IS NULL AND reviewed_at IS NULL) OR (request_status IN ('approved','rejected') AND reviewed_by_staff_id IS NOT NULL AND reviewed_at IS NOT NULL))
);
CREATE TABLE CheckIns (
 checkin_id INTEGER PRIMARY KEY,
 member_id INTEGER NOT NULL REFERENCES Members(member_id) ON DELETE RESTRICT,
 recorded_by_staff_id INTEGER NOT NULL REFERENCES Staff(staff_id) ON DELETE RESTRICT,
 checkin_at TEXT NOT NULL CHECK(length(trim(checkin_at))>0),
 checkout_at TEXT,
 CHECK(checkout_at IS NULL OR checkout_at>=checkin_at)
);
CREATE UNIQUE INDEX uq_open_checkin ON CheckIns(member_id) WHERE checkout_at IS NULL;

-- Issue #8 lookup indexes; existing UNIQUE constraints already index exact
-- email, invoice periods, transaction references and commission subscription.
CREATE INDEX idx_subscriptions_primary_member ON Subscriptions(primary_member_id);
CREATE INDEX idx_subscriptions_plan ON Subscriptions(plan_id);
CREATE INDEX idx_subscriptions_signup_staff ON Subscriptions(signup_staff_id);
CREATE INDEX idx_roster_member ON SubscriptionMembers(member_id);
CREATE INDEX idx_invoices_subscription_due ON Invoices(subscription_id, due_date);
CREATE INDEX idx_payments_invoice_result ON Payments(invoice_id, payment_result);
CREATE INDEX idx_commissions_staff ON Commissions(staff_id);
CREATE INDEX idx_requests_subscription_status ON MembershipRequests(subscription_id, request_status);
CREATE INDEX idx_requests_member ON MembershipRequests(requested_by_member_id);
CREATE INDEX idx_checkins_member_time ON CheckIns(member_id, checkin_at);
