# Prestige Fitness — Scope, Roles, and Workflows (Issue #1)

**Group:** Prestige Worldwide  
**Course:** CSC 4402 (Fall 2026)  
**Status:** Working specification for group review, not a finalized ER diagram or schema.  
**System:** Single-location fictional gym, SQLite + Python/Flask local demonstration. All data synthetic; payments simulated.

## 1. In-scope functions
- Register, find, edit and deactivate member profiles (including emergency contacts).
- Maintain individual and family subscription plans with monthly or annual billing.
- Store exactly one primary account holder per subscription and all associated members in a family roster.
- Store the staff member responsible for each new subscription.
- Track subscription status, effective dates, renewal preference and historical agreed price.
- Create invoices; track successful, partial, unsuccessful and overdue payments; show amounts due.
- Record a **one-time commission per new subscription**, credited to signup employee, with **higher commission for family plans**; not per family member.
- Allow members to view their own status, invoices and history and edit their own contact information.
- Allow **only the primary account holder** to request an upgrade, downgrade or cancellation.
- Require staff to approve/reject requests and apply subscription changes; requests do not directly modify the plan.
- Record member check-in/out; present staff summaries for memberships, payments, revenue and attendance.
- Provide five principal staff application interfaces; optional role-specific member view should reuse existing web application.

## 2. Out of scope for the core deliverable
- Actual payment processing or storage of payment card/bank account secrets.
- Multi-location operations, trainer/class booking, promotional codes, notifications, production identity verification and online hosting.
- Extensive authentication system; **decided:** use simulated login with a role/member selector for demonstration, **not described as secure authentication or production authorization**.
- A dedicated PlanBenefits table; benefits may appear in plan descriptions.

## 3. Roles and permission matrix

| Capability | Administrator / Manager | Front Desk / Staff | Individual Member | Additional Family Member | Primary Account Holder |
|---|---|---|---|---|---|
| View member profiles | Yes | Yes | Own only | Own only | Own and household roster summary |
| Register / edit member profiles | Yes | Yes | Edit own contact | Edit own contact | Edit own contact |
| Create subscriptions and enroll families | Yes | Yes | No | No | No |
| Modify subscription plans / prices | Yes | No | No | No | No |
| Apply subscription upgrade / downgrade / cancellation | Yes | No | No | No | No |
| View subscription status | Yes | Yes | Own membership | Own membership | Own subscription |
| View invoices and payment history | Yes | Yes | Own individual account only | No shared family billing | Shared family billing |
| Record simulated payments | Yes | Yes | No | No | No |
| Submit subscription change request | N/A | N/A | Yes, if primary holder | No | Yes |
| Approve / reject change requests | Yes | No | No | No | No |
| Check members in/out | Yes | Yes | No | No | No |
| View revenue, commissions, and reports | Yes | No commission or management reports | No | No | No |

**Interpretation:** “Individual Member” with an individual subscription is also its primary holder. Additional family members may manage their own contact information but cannot change the shared subscription or view the primary holder's payment account. Primary account holders can view household roster information but cannot edit other family members' profiles; staff manage those edits. Staff-managed changes must be attributed to the acting employee where feasible.

## 4. Essential records and relationships (conceptual; Issue #2 owns the formal schema)
- **Members:** people, not necessarily subscriptions.
- **MembershipPlans:** defined pricing/capacity and descriptions.
- **Subscriptions:** membership agreement, plan, primary account holder and signup staff employee.
- **SubscriptionMembers:** current/historical roster, allowing one subscription to cover several individuals.
- **Invoices:** subscription billing cycles and amounts owed.
- **Payments:** payment attempts/receipts against invoices.
- **CheckIns:** visits by individual members.
- **Staff:** employee role, identity and employment status.
- **Commissions:** one-time signup commission owed to the employee for each new subscription; amount snapshotted for history.
- **MembershipRequests:** primary-holder-initiated plan change/cancel requests, their decisions and reviewer.

There are **10 proposed core tables**; final attributes, referential rules, and constraints belong to Issues #2–#4.

## 5. Primary workflows

### A. New individual subscription
1. Staff searches or creates the member profile.
2. Staff chooses an individual plan and billing frequency, verifies contact details and selects primary holder.
3. System creates subscription/roster with the **signing employee ID** and contract price.
4. System records a pending signup commission based on the plan; commission is **earned only after the first successful subscription payment**.
5. Invoice and simulated payment may be recorded; access is determined by the agreed eligibility policy.

### B. New family subscription
1. Staff selects a family plan, primary account holder and family members (existing or new).
2. System validates that members are not over plan capacity and that the primary holder appears in the roster.
3. One subscription is created for the household, with a single billing account and staff signup attribution.
4. **One family-plan commission** is created for the entire subscription (not for each member); family amount exceeds individual-plan commission. It is **earned only after the first successful subscription payment**.
5. Attendance remains individual per member.

### C. Monthly or annual billing
1. Eligible subscription billing period generates an invoice once.
2. Staff records zero or more payment attempts; only successful amounts decrease the balance.
3. System displays unpaid, partially paid, paid or overdue account state, separate from member profile and subscription status.
4. Reports aggregate paid revenue and amounts outstanding; payment history is retained.

### D. Member change request
1. Primary account holder views their subscription and requests upgrade, downgrade or cancellation.
2. Request is stored as **pending**; subscription is unchanged.
3. A manager/administrator reviews, approves or rejects; decision and reviewer are recorded.
4. Approved upgrade or downgrade is scheduled for the **next billing date**, without prorating; the current plan and price remain effective until then. Rejected requests leave the subscription unchanged. Approved cancellation disables automatic renewal, while access continues through the end of the already-paid membership period.
5. Other family members cannot submit subscription changes.

### E. Check-in
1. Front desk identifies member.
2. System checks membership association and current access eligibility, including the **7-day grace period after an invoice becomes overdue**. Access is blocked once that grace period ends if the overdue balance remains unresolved. **Managers cannot override the block.**
3. If permitted, records check-in (optional checkout); otherwise shows denial reason.
4. Member and management views can display attendance history as allowed.

## 6. Status distinctions
- **Member profile:** active / inactive (record management, not evidence of a paid subscription).
- **Subscription:** pending / active / suspended / canceled / expired. A request to stop renewing need not immediately terminate already-paid access.
- **Invoice/account:** unpaid / partial / paid / overdue / voided.
- **Payment attempt:** success / failure.
- **Membership request:** pending / approved / rejected.
- **Commission:** pending / earned / paid / voided (illustrative values; commission starts pending at signup and is earned upon the first successful subscription payment).

These are distinct concepts: an active member profile may have an expired subscription or overdue invoice.

## 7. Recorded policy decisions (approved by project owner)
1. **Commissions — amounts decided:** Basic $10, Premium $20, Family $35, Family Plus $50 per new subscription. Commission is earned only after the first successful subscription payment. **Decided:** once earned, commissions are not reversed for subsequent cancellation or refund.
2. **Overdue check-in policy — decided:** allow a **7-day grace period after the invoice due date**. If an overdue balance remains after that period, deny check-in until resolved. Staff and managers cannot override this denial.
3. **Upgrade/downgrade timing — decided:** approved changes take effect on the **next billing date**, with **no prorated charges**. Until then, the existing plan, pricing, and access remain in effect.
4. **Subscription cancellation — decided:** approved cancellation disables automatic renewal; gym access remains valid through the end of the already-paid period, subject to normal eligibility rules. No immediate termination solely because of cancellation.
5. **Staff authorization — decided:** managers/administrators approve or reject change requests, apply subscription changes and access commission/management reports. Front desk employees register members/subscriptions, record payments and check-ins but cannot approve changes or view commissions. **Decided:** use simulated role/member selection for demonstration, not real login.
6. **Household visibility — decided:** primary account holders may view the family membership roster but cannot edit other family members' profiles. Staff handle edits to other family members' information. Each family member may still edit their own contact information.

All listed decisions have owner approval. Any later changes require explicit group review and updated documentation. Billing periods have inclusive start/end dates; the paid-through date is the final day of paid access. Invoice status is derived from payments and invoice due dates, and money is stored as integer cents.

## 8. Evidence required to complete Issue #1
- [x] Scope boundaries documented.
- [x] Staff, administrator, primary holder and additional family member responsibilities documented.
- [x] Five core workflows and separate status types documented.
- [ ] Group reviews and resolves policy questions in §7.
- [ ] Group explicitly approves this document as the baseline for Issue #2.

**Change control:** Only Issue #1 scope documentation is affected here; no runtime, database, UI, or tests have been implemented.
