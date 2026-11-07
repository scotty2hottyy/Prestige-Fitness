# Prestige Fitness — Billing, Eligibility, and Commission Rules (Issue #5)

**Group:** Prestige Worldwide | **Course:** CSC 4402 | **Status:** Documented design rules, **not executable code**  
**Authority:** [Approved scope/decisions](scope-and-workflows.md), [entity definitions](entity-attribute-specification.md), [relational schema](relational-schema.md). The ten-table architecture is unchanged.

## 1. Rule status legend

- **Approved** means the project owner explicitly selected the behavior in Issue #1/#2 discussions.
- **Derived implementation rule** means it follows from approved schema, integrity constraints or business requirements and needs to be enforced/tested in later issues.
- **Open** means the sources do not yet determine the behavior. Do not silently choose or claim user approval.

## 2. Enrollment and family capacity

**Approved:**
1. The signup employee is recorded in `Subscriptions.signup_staff_id`; each subscription has exactly one `primary_member_id`, which must be in the current `SubscriptionMembers` roster.
2. An individual plan allows one enrolled member. Family plans allow up to `MembershipPlans.max_members`; the primary account holder counts toward this limit.
3. A person cannot hold simultaneous active subscriptions (including family roster membership). Past subscriptions remain as dated history.
4. Enrolling, changing or removing a household member is staff-managed. Additional family members may see their own status and update their own contact details; the primary holder may see the roster but cannot edit another person's profile.

**Derived implementation rules:**
- Create a subscription, its current primary roster entry and its pending commission within a **single database transaction**; rollback everything on failure.
- Count current roster entries whose `joined_date` is on/before the effective date and whose `left_date` is NULL or on/after that date. Enforce family capacity at each roster change and at a planned downgrade's effective date.
- Preserve historical roster rows on removal by filling `left_date`, rather than deleting them. A plan switch cannot leave more members enrolled than the destination plan permits.

**Examples / edge cases:**
- Family (`max_members=4`): primary holder + 3 dependents = allowed. Fifth enrolled person = rejected.
- Family Plus (`max_members=6`): primary holder + 5 dependents = allowed. A move to Family must be blocked or delayed while more than four people are enrolled.
- A member removed from Family A may enroll in a different subscription once their old current membership has ended; overlapping active coverage is rejected.

## 3. Billing periods, invoices, and price snapshots

**Approved:**
1. Billing frequency can be **monthly or annual**. Both `MembershipPlans` prices and `Subscriptions.agreed_price_cents` use **integer cents**.
2. Billing-period `start` and `end` dates are **inclusive**; `paid_through_date` means the **last calendar date with paid access**.
3. A subscription keeps its contract price snapshot even if the advertised plan price changes.
4. An approved upgrade/downgrade becomes effective on the **next billing date**, with **no proration**. The old plan and agreed price continue until then.
5. A subscription's invoice can have full payments, partial payments or failed attempts; invoice status is **derived**, not a stored mutable status field.

**Derived implementation rules:**
- One invoice per `(subscription_id, billing_period_start, billing_period_end)` (the approved composite unique key). Rerunning invoice creation for that same period must not create duplicates.
- For consecutive periods the next period begins **the day after** the previous inclusive end date (avoid billing the same day twice). Store calendar dates in ISO `YYYY-MM-DD` form.
- Any new invoice amount comes from the agreed plan price **effective for that invoice period**, rather than retrospectively overwriting earlier invoice totals.
- `invoice_balance_cents = max(0, total_cents − SUM(successful payment amounts))`. Failed attempts remain in payment history but do not reduce balance. Transactional checks prohibit overpayment.
- Define a deterministic invoice display precedence. **Suggested derivation (pending implementation verification):** voided if is_voided; otherwise paid if balance is 0; otherwise overdue if current date > due_date; otherwise partial if successful amount > 0; otherwise unpaid. An overdue part-paid invoice displays overdue but retains its partial balance.
- A voided invoice does not contribute to outstanding debt. Do not void already-paid records or reverse successful payments without an explicit approved reversal/refund mechanism; that mechanism is **not specified** by the current 10-table schema.

**Illustrative invoices:**
| Scenario | total_cents | Successful paid_cents | Balance | Display |
|---|---:|---:|---:|---|
| New unpaid invoice before due date | 8000 | 0 | 8000 | unpaid |
| Two payments ($30 + $50) before due date | 8000 | 8000 | 0 | paid |
| Partial payment ($30), due date future | 8000 | 3000 | 5000 | partial |
| Partial payment ($30), due date past | 8000 | 3000 | 5000 | overdue (with partial balance) |
| Failed payment of $80 | 8000 | 0 | 8000 | unpaid before due date |
| Voided unpaid charge | 8000 | 0 | excluded | voided |

**Open for implementation specification:** month-end anniversary conventions (e.g., Jan 31 to February), annual leap-day handling, and how `paid_through_date` advances when full vs partial invoices are paid. The sources establish the meaning of paid-through date but do **not** prescribe these exact computations.

## 4. Overdue payments and eligibility to check in

**Approved:**
- An unpaid invoice allows a **7-calendar-day grace period after its due date**.
- Once the grace period ends, outstanding debt blocks gym entry. **Neither front-desk staff nor managers can override the access block.**
- An active member profile is not the same as an active/eligible subscription.
- Approved cancellation does not revoke access solely because auto-renew has been turned off; already-paid access continues through `paid_through_date`, subject to normal eligibility rules.

**Date boundary example (approved 7-day duration, explicit implementation interpretation):**
- Invoice due **November 10**. Grace days = **November 11–17 inclusive**. An unresolved balance blocks check-in **starting November 18**.
- If that overdue balance is paid in full before check-in, the overdue restriction no longer applies. A member may still be denied for a separate reason (suspension, nonmember, expired paid access, etc.).

**Derived eligibility sequence** (all checks before committing CheckIns):
1. Member profile must be active.
2. Member must have a roster association effective on the check-in date; primary and additional family members both have individual CheckIns.
3. Subscription must be within its effective access dates, and not independently suspended/expired. `auto_renew=0` alone is **not** a denial.
4. Check for unresolved invoice balances whose due date + 7 calendar days is **before** the check-in date. Any such past-grace balance denies entry with no override.
5. If eligible, create one check-in entry, rejecting a duplicate currently open visit.

**Important distinction requiring later tests:** A grace period is an **exception for an overdue invoice**, not a permanent extension of a membership that has already reached its paid-through/end date. The interaction between never-paid brand-new subscriptions and initial grace admission remains **open**, since enrollment payment timing was not explicitly approved.

## 5. Upgrade, downgrade, cancellation, and renewal

**Approved:**
1. Only the **primary account holder** may submit upgrade, downgrade, or cancellation requests.
2. Members do not directly change subscriptions; manager/administrator approval is required. Front-desk staff cannot approve or apply the change.
3. A pending request changes **nothing** about the subscription.
4. Approved upgrade/downgrade is scheduled for `next_billing_date`; no charge/refund proration, old access/price until effective date.
5. Approved cancellation disables `auto_renew`, but paid-through access stays in force until the last prepaid day.

**Derived implementation rules:**
- Save request, reviewer, reviewed time and status in `MembershipRequests`; plan changes may occupy `Subscriptions.pending_plan_id` and `pending_plan_effective_date` (both set or both NULL).
- At the effective billing date, apply the pending plan/price atomically with the correct next invoice. Never recalculate old invoices.
- Reject conflicting pending requests (e.g., simultaneous upgrade and cancellation). Maintain the original signup employee attribution and original signup commission after a plan change.
- Turning off auto-renew prevents *future* subscription renewal and corresponding future bills; any existing debt or payment history is retained.
- Cancellation approval may occur earlier than access ending. Represent cancellation and entitlement end separately rather than immediately treating every canceled status as access denied.

**Examples / edge cases:**
- Premium $45/month, approved upgrade November 12, next billing December 1: November remains Premium $45; Family plan begins December 1 at the then-applicable approved plan price, provided family capacity rules hold.
- Primary holder requests cancellation November 12 with paid-through November 30: auto-renew off, access allowed through November 30 (assuming no separate overdue restriction), denied December 1.
- Additional family member submits cancellation: reject; request not entered as a valid actionable request.

**Open:** exact recurring bill creation time, how to handle overdue invoices during cancellation, and exact subscription status enum transition timing. No new enum/table is authorized here.

## 6. Signup commissions

**Approved:**
- **One one-time commission per new subscription**, **not per enrolled person**, credited to the employee whose `staff_id` was recorded at signup.
- The commission begins **pending** and becomes **earned only after the first successful payment on any invoice for that subscription**.
- Family subscription commissions are higher.
- Once earned, a commission **cannot be reversed**, even if the subscription later cancels or is refunded.
- Fixed fictitious payout schedule:

| New subscription plan | Commission (USD) | Integer cents |
|---|---:|---:|
| Basic | $10 | 1000 |
| Premium | $20 | 2000 |
| Family | $35 | 3500 |
| Family Plus | $50 | 5000 |

**Derived implementation rules:**
- Capture `amount_cents` from plan rates as a historical snapshot in a `Commissions` row when the subscription is created.
- Unique `Commissions.subscription_id` prevents paying twice for the same new subscription, even when a Family plan has multiple people.
- On first **successful** payment, change pending → earned, set earned_at. Failure alone does not earn commission; later successful/partial payment qualifies because the approved decision says *first successful payment*, not *fully settled first invoice*.
- Track `paid_at` separately if a commission is later paid to staff. A commission already earned remains earned/paid despite cancellation/refund.
- No additional signup commission is created on subsequent **plan upgrade**, downgrade, annual renewal, or extra family member enrollment.
- Do not change original signup_staff_id on a subscription when another employee processes a payment.

**Examples / edge cases:**
- Four-person Family subscription: **one** pending $35 commission, not four $35 awards.
- First $20 successful partial payment toward $80 family invoice: the $35 pending commission becomes earned **once**, despite the remaining invoice balance.
- Failed $80 card attempt: commission remains pending. A later successful payment earns it exactly once.
- After commission earned, subsequent cancellation/refund: keep earned commission recorded and unchanged.
- Updating plan's advertised commission rate later does not retroactively change existing Commissions.amount_cents.

**Open:** whether the gym actually sends staff commission payouts or merely records earned commissions; the existing table permits `paid` status and paid_at, but no payroll integration is required.

## 7. Status and history integrity

- Member profiles: `active|inactive`.
- Subscriptions: `pending|active|suspended|canceled|expired`; cancellation request, renewal flag and paid-through access are conceptually separate.
- Invoices: **derived** `unpaid|partial|paid|overdue|voided`.
- Payments: `success|failure`.
- Requests: `pending|approved|rejected`.
- Commissions: `pending|earned|paid|voided` (do not void an earned commission).
- Past invoices, payments, roster periods, change requests and earned commissions survive member deactivation.
- Simulated member/staff selection demonstrates role-scoped behavior but is **not production authentication**.

## 8. Future implementation tests / acceptance scenarios

| Scenario | Expected |
|---|---|
| Basic single-member subscription | Only one current roster entry |
| Family at capacity + attempt another member | Reject without partial write |
| Duplicate concurrent active membership | Reject |
| Same invoice generated twice for one period | Exactly one invoice |
| Full payment in multiple successful installments | Balance zero; paid |
| Failed payment attempt | Balance unchanged |
| Successful payment exceeding remaining amount | Reject transaction |
| Partial payment, bill past due | Show overdue with outstanding balance |
| Due Nov 10, unpaid, check-in Nov 17 | Allowed **by grace rule** if other eligibility conditions satisfied |
| Due Nov 10, unpaid, check-in Nov 18 | Denied, no manager override |
| Upgrade approved mid-month | Current plan until next billing date, no proration |
| Cancellation approved with paid-through date future | No renewal; access through paid-through date |
| Additional family member attempts change request | Reject |
| First successful partial payment | One commission transitions pending → earned |
| Repeated successful payments | No duplicate commission |
| Four family members under one Family plan | One $35 commission |
| Refund/cancellation after commission earned | Earned commission remains |
| Family Plus downgrade with six current members to Family (four max) | Block until roster fits new capacity |

## 9. Open implementation details (not owner-approved yet)

The core decisions are complete; these details should be resolved before coding their respective services:
1. Calendar-month and leap-year billing anniversary behavior.
2. Precisely when an initial subscription gains access if it has never made any successful payment, and how partial payments affect paid-through dates.
3. Operational handling of outstanding invoices on cancellation and whether any refund entries are simulated. The current model has no refund transaction type.
4. When subscription `status` transitions to canceled vs expired, while separating that status from paid-through access.
5. Whether staff commission payment is merely reportable or simulated as paid.

These are **not** new features or schema changes; preserve the ten approved tables and escalate any needed additional structure for explicit approval.

## 10. Issue #5 completion evidence

- [x] Renewal and cancellation behavior described with effective-date examples.
- [x] Seven-day overdue grace rule and non-override requirement documented.
- [x] Plan capacity, primary member and historical roster rules documented.
- [x] Payment amount, invoice balance and partial/failed payment scenarios documented.
- [x] One-time plan-based commission rate table, trigger, snapshots and non-reversal documented.
- [x] Acceptance-test scenarios supplied for later executable tests.
- [x] Unspecified implementation details are explicitly identified instead of fabricated.

**Scope:** Documentation only; no changes to approved entities, ER diagram, database DDL, code, or runtime.
