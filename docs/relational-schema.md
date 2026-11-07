# Prestige Fitness — Relational Schema and Normalization (Issue #4)

**Group:** Prestige Worldwide | **Course:** CSC 4402 | **Status:** Logical schema documentation (no database implementation)  
**Basis:** [Issue #2 approved entity attributes](entity-attribute-specification.md), [Issue #3 E-R diagram](er-diagram.md), and [Issue #1 business scope](scope-and-workflows.md).

## Relational notation

The ten relations below reproduce the approved 91 attributes. **Bold** denotes the primary key; `FK → Relation(column)` denotes a foreign key; `UQ` means a declared unique constraint/index. All primary keys are integer surrogate identifiers. Columns not designated optional are NOT NULL. The precise SQLite-oriented types, enumerated values and field-by-field requirements are in the [Issue #2 specification](entity-attribute-specification.md). Dates and times are ISO 8601 text; monetary values are integer cents.

### 1. Members
**Members**(**member_id**, first_name, last_name, date_of_birth, email, phone, street_address, city, state, postal_code, emergency_contact_name, emergency_contact_phone, registered_at, profile_status)

- **PK:** member_id; **UQ:** email (case-insensitive after normalization).
- Optional: phone, street_address, city, state, postal_code, emergency_contact_name, emergency_contact_phone.
- One person has one profile; an inactive profile is not deleted, preserving references and history.

### 2. MembershipPlans
**MembershipPlans**(**plan_id**, plan_name, description, plan_category, monthly_price_cents, annual_price_cents, max_members, signup_commission_cents, is_available)

- **PK:** plan_id; **UQ:** plan_name.
- Optional: description. Category is `individual` or `family`; individual capacity must equal 1; prices and commissions are nonnegative integer cents.
- Commission catalog: Basic 1000, Premium 2000, Family 3500, Family Plus 5000 cents. Benefits may be described in `description`, not a separate table.

### 3. Staff
**Staff**(**staff_id**, first_name, last_name, email, role, employment_status)

- **PK:** staff_id; **UQ:** normalized email.
- Role is `manager` or `front_desk`; authorization uses simulated role selection in this course prototype, not production authentication.

### 4. Subscriptions
**Subscriptions**(**subscription_id**, plan_id, primary_member_id, signup_staff_id, start_date, end_date, paid_through_date, next_billing_date, billing_frequency, agreed_price_cents, subscription_status, auto_renew, pending_plan_id, pending_plan_effective_date, created_at)

- **PK:** subscription_id.
- **FK:** plan_id → MembershipPlans(plan_id), primary_member_id → Members(member_id), signup_staff_id → Staff(staff_id); optional pending_plan_id → MembershipPlans(plan_id).
- Optional: end_date, paid_through_date, next_billing_date, pending_plan_id, pending_plan_effective_date.
- Required billing_frequency `monthly|annual`; status `pending|active|suspended|canceled|expired`; auto_renew boolean. Approved plan changes use pending_plan_id + pending_plan_effective_date together until next billing (no proration).
- Agreed price is a **historical contract snapshot**, not a duplicate of the current catalog price. A primary holder must also appear in the active roster, a cross-table transaction invariant.

### 5. SubscriptionMembers
**SubscriptionMembers**(**subscription_member_id**, subscription_id, member_id, family_relationship, joined_date, left_date)

- **PK:** subscription_member_id.
- **FK:** subscription_id → Subscriptions(subscription_id); member_id → Members(member_id).
- Optional: family_relationship, left_date.
- Unique **open** roster row per (subscription_id, member_id) when left_date IS NULL (partial unique index). Former membership rows remain for history; repeated enrollment after leaving is possible.
- This junction resolves the **M:N relationship** between members and subscriptions over time. Enforce primary-holder inclusion, plan capacity and absence of overlapping active subscriptions transactionally.

### 6. Invoices
**Invoices**(**invoice_id**, subscription_id, billing_period_start, billing_period_end, issued_date, due_date, total_cents, is_voided, created_at)

- **PK:** invoice_id; **FK:** subscription_id → Subscriptions(subscription_id).
- **UQ:** (subscription_id, billing_period_start, billing_period_end) to prevent duplicate billing for an identical period.
- Inclusive period start and end; due_date ≥ issued_date; nonnegative total; is_voided boolean.
- **Do not store invoice_status:** derive `voided|paid|partial|overdue|unpaid` from voiding, invoice total, successful payment sum and due date. A single defined precedence is needed (e.g. voided → paid → overdue/partial/unpaid depending on the display specification); do not create an inconsistent second status field.
- Gym access remains available during the 7 calendar days after an unpaid invoice's due date, then is blocked while unpaid; no manager override.

### 7. Payments
**Payments**(**payment_id**, invoice_id, recorded_by_staff_id, payment_at, amount_cents, payment_method, transaction_reference, payment_result)

- **PK:** payment_id.
- **FK:** invoice_id → Invoices(invoice_id); recorded_by_staff_id → Staff(staff_id).
- Optional: transaction_reference; **UQ:** nonnull transaction_reference.
- amount_cents > 0; method `cash|card|bank_transfer`; result `success|failure`.
- Only successful payments count toward balance and first-payment commission earning; failed attempts remain auditable. Total successful payments cannot exceed invoice total (transactional check). Do not store payment card/bank credentials.

### 8. Commissions
**Commissions**(**commission_id**, subscription_id, staff_id, amount_cents, commission_status, created_at, earned_at, paid_at)

- **PK:** commission_id; **FK:** subscription_id → Subscriptions(subscription_id), staff_id → Staff(staff_id).
- **UQ:** subscription_id. This enforces **at most one signup commission per subscription**, not one per family member.
- Optional: earned_at, paid_at. Commission status `pending|earned|paid|voided`.
- Commission staff must match subscription.signup_staff_id. A pending commission becomes earned after the **first successful subscription payment**; once earned it is not reversed on cancellation/refund. amount_cents snapshots the rate from the signup plan, intentionally preserving historical value.

### 9. MembershipRequests
**MembershipRequests**(**request_id**, subscription_id, requested_by_member_id, request_type, requested_plan_id, reason, request_status, submitted_at, reviewed_by_staff_id, reviewed_at, effective_date)

- **PK:** request_id.
- **FK:** subscription_id → Subscriptions(subscription_id), requested_by_member_id → Members(member_id); optional requested_plan_id → MembershipPlans(plan_id), reviewed_by_staff_id → Staff(staff_id).
- Optional: requested_plan_id, reason, reviewed_by_staff_id, reviewed_at, effective_date.
- Request type `upgrade|downgrade|cancellation`; status `pending|approved|rejected`. Upgrades/downgrades must specify a requested plan; cancellations must not.
- Only current subscription.primary_member_id may submit a request; only a manager may review it. While pending, no subscription change occurs; approved plan changes take effect at the next billing date, cancellation stops future renewal but preserves already-paid access. Reviewed status and reviewer/time must be consistent.

### 10. CheckIns
**CheckIns**(**checkin_id**, member_id, recorded_by_staff_id, checkin_at, checkout_at)

- **PK:** checkin_id.
- **FK:** member_id → Members(member_id), recorded_by_staff_id → Staff(staff_id).
- Optional: checkout_at (if present must be ≥ checkin_at).
- At most one open visit per member (partial unique index on member_id when checkout_at IS NULL). Check-in eligibility is derived from live roster, subscription and billing/access rules; it is not stored redundantly.

## Key relationships and cardinalities

| Relationship | Child FK | Cardinality and requirement |
|---|---|---|
| MembershipPlans → Subscriptions | Subscriptions.plan_id | One plan to zero/many subscriptions; each subscription has exactly one plan |
| MembershipPlans → Subscriptions (pending plan) | Subscriptions.pending_plan_id | Optional plan for pending change |
| Members → Subscriptions (primary account holder) | Subscriptions.primary_member_id | One member to zero/many subscriptions; each subscription has one primary holder |
| Staff → Subscriptions | Subscriptions.signup_staff_id | One employee to zero/many signups |
| Subscriptions → SubscriptionMembers | SubscriptionMembers.subscription_id | One subscription to zero/many historical roster entries |
| Members → SubscriptionMembers | SubscriptionMembers.member_id | One member to zero/many historical roster entries; M:N resolved via junction |
| Subscriptions → Invoices | Invoices.subscription_id | One subscription to zero/many invoices |
| Invoices → Payments | Payments.invoice_id | One invoice to zero/many payment attempts |
| Staff → Payments | Payments.recorded_by_staff_id | One staff employee to zero/many recorded payments |
| Subscriptions → Commissions | Commissions.subscription_id (UQ) | One subscription to zero/one commission row |
| Staff → Commissions | Commissions.staff_id | One employee to zero/many commissions |
| Subscriptions → MembershipRequests | MembershipRequests.subscription_id | One subscription to zero/many requests |
| Members → MembershipRequests | MembershipRequests.requested_by_member_id | One member to zero/many requests |
| MembershipPlans → MembershipRequests | MembershipRequests.requested_plan_id | Optional target plan; required for upgrade/downgrade |
| Staff → MembershipRequests | MembershipRequests.reviewed_by_staff_id | Optional reviewing employee until decision |
| Members → CheckIns | CheckIns.member_id | One member to zero/many check-ins |
| Staff → CheckIns | CheckIns.recorded_by_staff_id | One employee to zero/many recorded check-ins |

**17 FK relationships** appear in the approved ER diagram. Several are required child-to-parent links even though a parent can have zero associated records. Not all semantic constraints (capacity, primary ownership, effective dates) can be expressed as a simple FK and must be transactionally enforced and tested in later issues.

## Normalization rationale

### First Normal Form (1NF)
- Each row represents one member, plan, employee, subscription, roster membership interval, invoice, payment attempt, commission, request, or visit.
- Fields are atomic and single-valued. Family member lists are **not** stored as repeated columns or comma-separated values in Subscriptions.
- Payment attempts are individual rows, rather than multiple payment columns on Invoices.

### Second Normal Form (2NF)
- Every relation uses a single-column surrogate primary key. As a result, non-key attributes cannot depend on only part of a composite primary key.
- Important alternate keys remain enforced: normalized member/staff email; plan name; subscription + billing period; commission subscription; and the partial unique open-roster pair.

### Third Normal Form (3NF)
- Member contact fields depend on member_id, **not** subscription_id; staff contact/role depend on staff_id, **not** subscription_id.
- Subscription plan names, capacities and advertised prices are held in MembershipPlans rather than copied into each subscription.
- Invoice totals and periods belong to Invoices; each payment attempt belongs to Payments. A changing invoice balance is **calculated** from payments rather than stored redundantly.
- Primary member identity and relationship history are separated: Subscriptions names the primary holder; SubscriptionMembers describes all enrolled people and dates.
- Commission amounts are historical **event snapshots**, not an attempt to redundantly reflect the plan's current rate. Similarly, agreed_price_cents records the actual subscription agreement and does not need to equal the plan's current advertised price.
- Pending approved plan change information in Subscriptions reflects current scheduled state; MembershipRequests retains submitted request/decision history. Service code must update both atomically to avoid inconsistencies.

**Qualification:** This is a logical 3NF design assessment under the stated business meanings, not an automated proof for every possible functional dependency. Snapshot fields and current-state scheduling are deliberately retained for business history/workflow. No extra entity is introduced to represent benefit definitions or plan-transition logs.

## Implementation-oriented integrity checklist (for later issues)

**Single-row and schema constraints**
- PKs and all required FK references; enable `PRAGMA foreign_keys=ON` per SQLite connection.
- Unique normalized emails, unique plan name, unique subscription commission, unique invoice billing period, unique nonnull payment reference.
- Partial unique open-roster and open-checkin indexes.
- CHECK for allowed status/method/category values, positive and nonnegative integer-cent amounts, boolean flags, and same-row date ordering.
- Paired nullability for pending-plan fields and request review fields; type/target-plan consistency.

**Transactional, cross-table validation**
- Create subscription and primary roster atomically; primary_member_id must refer to an actively enrolled roster member.
- Reject family capacity overages and simultaneous active memberships; ensure changes do not invalidate capacity.
- Commission employee equals signup employee; earn commission exactly once on first successful payment.
- Reject overpayments and duplicate invoices. Preserve historical payment attempts and earnings.
- Accept member requests only from the primary holder; staff manager approval applies future changes without proration.
- Deny check-in after the 7-day overdue grace period with no override; allow already-paid canceled members through paid_through_date.
- Use simulated role selection strictly for a classroom demo, not real security.

## Verification and scope

The **10 relation definitions and 91 attribute names** above are transcribed from the approved Issue #2 specification. Relationship list matches Issue #3 (17 named FK links), including optional plan references and nullable reviewer. This document describes logical schema and normalization only; **no SQLite DDL, migrations, server, UI, or executable tests are implemented here**.

[Next planned work: Issue #5 — billing, eligibility, and commission business rules](https://github.com/scotty2hottyy/Prestige-Fitness/issues/5).
