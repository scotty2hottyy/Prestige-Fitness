# Issue #2 — Entity and Attribute Specification

**Project:** Prestige Fitness (Prestige Worldwide, CSC 4402)  
**Status:** Design approved by project owner for Issue #2; broader group signoff, if required, is tracked separately in Issue #1. Formal ER diagram is Issue #3; relational normalization details are Issue #4; SQL implementation is Issue #7.  
**Source of business rules:** [Issue #1 scope and workflows](scope-and-workflows.md).

The system uses **10 core entities**. There is no `PlanBenefits` entity. Types below are **SQLite-oriented logical types**; the actual CREATE TABLE statements will be produced in the database implementation issue, not here.

## Conventions and constraints

- `PK` = primary key; `FK` = foreign key; `NN` = NOT NULL; `UQ` = unique.
- Use `INTEGER` surrogate IDs. All FK columns have the same integer domain as their target PK.
- Store money as **integer cents** (never SQLite REAL) and dates/times as validated ISO 8601 `TEXT` in UTC, unless a local calendar date is explicitly intended.
- Require `PRAGMA foreign_keys = ON` on every SQLite connection.
- All enum-like `TEXT` fields have documented allowed values and SQL `CHECK` constraints at implementation.
- Historical financial records are not hard-deleted through ordinary member/profile operations. Use logical deactivation and status changes.
- `NULL` means unavailable or inapplicable; non-null fields must not be blank after application validation.
- `*_at` is a UTC timestamp, `*_date` a calendar date.
- For case-insensitive unique emails, normalize (trim/lowercase) at write time and/or use a case-insensitive unique index.

## 1. Members

| Attribute | Type | Constraints / meaning |
|---|---|---|
| member_id | INTEGER | PK |
| first_name | TEXT | NN |
| last_name | TEXT | NN |
| date_of_birth | TEXT | NN; ISO date, not later than current date |
| email | TEXT | NN, UQ case-insensitive |
| phone | TEXT | optional |
| street_address | TEXT | optional |
| city | TEXT | optional |
| state | TEXT | optional |
| postal_code | TEXT | optional |
| emergency_contact_name | TEXT | optional |
| emergency_contact_phone | TEXT | optional |
| registered_at | TEXT | NN; timestamp |
| profile_status | TEXT | NN; active / inactive |

Member identity is independent of subscription access. A member may have historical subscriptions even when their profile is inactive.

## 2. MembershipPlans

| Attribute | Type | Constraints / meaning |
|---|---|---|
| plan_id | INTEGER | PK |
| plan_name | TEXT | NN, UQ |
| description | TEXT | optional; includes narrative benefits (no separate benefits table) |
| plan_category | TEXT | NN; individual / family |
| monthly_price_cents | INTEGER | NN, >=0 |
| annual_price_cents | INTEGER | NN, >=0 |
| max_members | INTEGER | NN, >=1; individual plans exactly 1 |
| signup_commission_cents | INTEGER | NN, >=0; sample Basic=1000, Premium=2000, Family=3500, Family Plus=5000 |
| is_available | INTEGER | NN, 0 or 1 |

Current plan prices and commission rates are catalog values; existing subscriptions and commissions preserve the values agreed at signup. **Approved financial representation:** use integer cents instead of floating-point types.

## 3. Staff

| Attribute | Type | Constraints / meaning |
|---|---|---|
| staff_id | INTEGER | PK |
| first_name | TEXT | NN |
| last_name | TEXT | NN |
| email | TEXT | NN, UQ case-insensitive |
| role | TEXT | NN; manager / front_desk |
| employment_status | TEXT | NN; active / inactive |

Administrators/managers may approve requests and view commission reports. Front desk may register members, subscriptions, payments and check-ins; they cannot approve changes or view commissions. Role selection is simulated for the class demo, not production authentication.

## 4. Subscriptions

| Attribute | Type | Constraints / meaning |
|---|---|---|
| subscription_id | INTEGER | PK |
| plan_id | INTEGER | NN, FK -> MembershipPlans.plan_id |
| primary_member_id | INTEGER | NN, FK -> Members.member_id |
| signup_staff_id | INTEGER | NN, FK -> Staff.staff_id |
| start_date | TEXT | NN, ISO date |
| end_date | TEXT | optional; cannot precede start date; end of access/contract |
| paid_through_date | TEXT | optional; last date covered by successful payment |
| next_billing_date | TEXT | optional; next charge date when renewing |
| billing_frequency | TEXT | NN; monthly / annual |
| agreed_price_cents | INTEGER | NN, >=0; price snapshot for present plan |
| subscription_status | TEXT | NN; pending / active / suspended / canceled / expired |
| auto_renew | INTEGER | NN; 0 or 1 |
| pending_plan_id | INTEGER | optional, FK -> MembershipPlans.plan_id; approved plan change awaiting next billing |
| pending_plan_effective_date | TEXT | optional; must accompany pending_plan_id |
| created_at | TEXT | NN |

`primary_member_id` must also be a current row in SubscriptionMembers, checked transactionally. Each subscription belongs to one plan, has one primary holder, and was registered by one staff employee. Approved plan changes stay pending until next billing; no proration. Approved cancellations set `auto_renew=0` while paid-through access continues. If `end_date` is used for future expiration, distinguish it from the date cancellation was requested; the final SQL design must preserve that meaning.

## 5. SubscriptionMembers (junction / roster history)

| Attribute | Type | Constraints / meaning |
|---|---|---|
| subscription_member_id | INTEGER | PK |
| subscription_id | INTEGER | NN, FK -> Subscriptions.subscription_id |
| member_id | INTEGER | NN, FK -> Members.member_id |
| family_relationship | TEXT | optional; self / spouse / child / other |
| joined_date | TEXT | NN, ISO date |
| left_date | TEXT | optional; >= joined_date |

A member may appear in historical subscriptions and a subscription may have multiple members. **Approved:** one current primary holder per subscription, enforce plan capacity, and reject simultaneous active memberships. **At most one open roster association for a given (subscription_id, member_id)** is required via a partial unique index (`left_date IS NULL`). Prevent overlapping current subscriptions and enforce plan capacity in a transaction. Avoid a redundant `is_primary` flag: the primary holder is identified by Subscriptions.primary_member_id.

## 6. Invoices

| Attribute | Type | Constraints / meaning |
|---|---|---|
| invoice_id | INTEGER | PK |
| subscription_id | INTEGER | NN, FK -> Subscriptions.subscription_id |
| billing_period_start | TEXT | NN, date |
| billing_period_end | TEXT | NN, date; >= start |
| issued_date | TEXT | NN |
| due_date | TEXT | NN; >= issued_date |
| total_cents | INTEGER | NN, >=0 |
| is_voided | INTEGER | NN; 0 or 1 |
| created_at | TEXT | NN |

**UQ:** (`subscription_id`, `billing_period_start`, `billing_period_end`) prevents duplicate bills for a period. The displayed status unpaid / partial / paid / overdue / voided is **derived** from successful payment totals, due date and `is_voided`, not stored independently. **Billing period boundaries are inclusive** (`billing_period_start` and `billing_period_end`). Overdue access remains available for **7 calendar days after due_date** and is then blocked if the overdue balance is unresolved; **no manager override** is allowed. Apply this rule to access, not profile status.

## 7. Payments

| Attribute | Type | Constraints / meaning |
|---|---|---|
| payment_id | INTEGER | PK |
| invoice_id | INTEGER | NN, FK -> Invoices.invoice_id |
| recorded_by_staff_id | INTEGER | NN, FK -> Staff.staff_id |
| payment_at | TEXT | NN |
| amount_cents | INTEGER | NN, >0 |
| payment_method | TEXT | NN; cash / card / bank_transfer |
| transaction_reference | TEXT | optional; UQ when supplied |
| payment_result | TEXT | NN; success / failure |

All attempted payments remain in history; only successes count toward invoice balance or trigger commissions. Overpayment is prohibited transactionally (a cross-row total cannot be reliably enforced by a single row CHECK). No actual card, account, or bank credentials are stored.

## 8. Commissions

| Attribute | Type | Constraints / meaning |
|---|---|---|
| commission_id | INTEGER | PK |
| subscription_id | INTEGER | NN, FK -> Subscriptions.subscription_id; **UQ** |
| staff_id | INTEGER | NN, FK -> Staff.staff_id |
| amount_cents | INTEGER | NN, >=0; snapshot from plan at signup |
| commission_status | TEXT | NN; pending / earned / paid / voided |
| created_at | TEXT | NN |
| earned_at | TEXT | optional; first successful payment timestamp |
| paid_at | TEXT | optional; staff payout timestamp |

Exactly **one commission per new subscription**, not per family member. `staff_id` must equal Subscriptions.signup_staff_id (validated by service transaction). It starts pending and becomes earned **only when the first successful payment on any invoice of that subscription is recorded**. Family plan amounts are higher than individual plans. **Approved:** earned commissions are permanent and are not reversed when the subscription is canceled or refunded.

## 9. MembershipRequests

| Attribute | Type | Constraints / meaning |
|---|---|---|
| request_id | INTEGER | PK |
| subscription_id | INTEGER | NN, FK -> Subscriptions.subscription_id |
| requested_by_member_id | INTEGER | NN, FK -> Members.member_id |
| request_type | TEXT | NN; upgrade / downgrade / cancellation |
| requested_plan_id | INTEGER | optional FK -> MembershipPlans.plan_id; required for upgrade/downgrade, NULL for cancellation |
| reason | TEXT | optional |
| request_status | TEXT | NN; pending / approved / rejected |
| submitted_at | TEXT | NN |
| reviewed_by_staff_id | INTEGER | optional FK -> Staff.staff_id |
| reviewed_at | TEXT | optional |
| effective_date | TEXT | optional; scheduled plan-change date or cancellation access cutoff as defined by policy |

Only the subscription's **primary_member_id** may request changes; manager role required for review/approval. Review metadata must be set together. For upgrades/downgrades, approved request is scheduled on next billing date without proration. For cancellation, renewal is disabled and paid-through access retained. Transactionally reject conflicting pending change requests for the same subscription.

## 10. CheckIns

| Attribute | Type | Constraints / meaning |
|---|---|---|
| checkin_id | INTEGER | PK |
| member_id | INTEGER | NN, FK -> Members.member_id |
| recorded_by_staff_id | INTEGER | NN, FK -> Staff.staff_id |
| checkin_at | TEXT | NN |
| checkout_at | TEXT | optional; >= checkin_at |

Check-in eligibility derives from a current association in SubscriptionMembers, subscription state, paid-through/access dates and overdue 7-day grace policy. A check-in does not itself update subscription state. Reject multiple open check-ins for the same member (partial unique index on `member_id WHERE checkout_at IS NULL`).

## Relationships and optionality

| Parent → child | Cardinality | Integrity note |
|---|---|---|
| MembershipPlans → Subscriptions | 1:N | Subscription has exactly one current plan |
| MembershipPlans → Subscriptions (pending) | 1:N optional | Pending change only |
| Members → Subscriptions (primary) | 1:N | Primary must be in current roster |
| Staff → Subscriptions (signup) | 1:N | Signup staff required |
| Members ↔ Subscriptions | M:N via SubscriptionMembers | Historical dates; concurrent access constraints |
| Subscriptions → Invoices | 1:N | May be zero before first billing |
| Invoices → Payments | 1:N | May have zero or many attempts |
| Subscriptions → Commissions | 1:0..1 | Exactly one on new signup once created |
| Staff → Commissions | 1:N | Commission credited to signup employee |
| Subscriptions → MembershipRequests | 1:N | Request can be absent |
| Members → MembershipRequests | 1:N | Requester must be primary holder |
| Staff → MembershipRequests (reviewer) | 1:N optional | NULL while pending |
| Members → CheckIns | 1:N | May have no visits |
| Staff → Payments / CheckIns | 1:N | Records acting employee |

## Critical cross-table invariants (implemented/tested later)

1. Primary holder is included among active roster members, and active roster count does not exceed selected plan's `max_members`.
2. No active member can simultaneously occupy conflicting current subscriptions; historical rows are allowed.
3. Staff signup attribution is immutable and commission staff matches signup staff.
4. Commission is pending until **first successful subscription payment**, never earned per individual family member.
5. A pending request does not mutate a subscription. Only manager approval can schedule or apply it.
6. Existing approved upgrade/downgrade remains priced on current plan until **next billing date**, with no proration.
7. Canceled memberships stop renewals yet retain access through the paid membership period.
8. Unpaid invoice blocks entry after due date + 7 calendar days; managers cannot override this restriction.
9. Invoicing and payment totals preserve history, including failures and partially paid invoices.
10. Simulated role selection is **not secure login** and must not be marketed or deployed as authorization.

## Approved design decisions and implementation notes

- **Commission reversals — approved:** once earned, commissions are permanent, including after subscription cancellation or refund.
- **Overdue-entry overrides — approved:** managers cannot override the 7-day grace period or access block.
- **Billing-period dates — approved:** start and end dates are inclusive. `paid_through_date` is the final calendar date of paid access.
- **Member billing visibility — approved in Issue #1:** additional family members cannot see the family billing account; the primary holder can.
- **Additional modeling constraint:** 10 tables only; approved plan changes are represented by MembershipRequests plus pending fields on Subscriptions. If the team later needs complete historical plan transitions, request audit history is available but a separate plan-change ledger would be a scope change.

## Issue #2 completion checklist

- [x] All ten core entities defined with names and descriptions.
- [x] Fields, SQLite-oriented types, PKs, FKs, nullability and uniqueness defined.
- [x] Cardinalities and important cross-table constraints documented.
- [x] Approved scope/commission/grace-period/renewal/role policies incorporated.
- [x] Project owner approved all seven Issue #2 design decisions; group-wide review, if needed, is separate from this issue.

**No SQL tables, runtime, tests or UI are created as part of Issue #2.**
