# Prestige Fitness — Entity-Relationship Diagram (Issue #3)

**Group:** Prestige Worldwide  
**Source:** [Approved Issue #2 entity specification](entity-attribute-specification.md) and [Issue #1 scope](scope-and-workflows.md).  
**Editable source:** [prestige-fitness-er.mmd](prestige-fitness-er.mmd). GitHub renders the following Mermaid E-R diagram directly in this Markdown document.

## Complete E-R diagram

```mermaid
erDiagram
    MEMBERS {
        int member_id PK
        string first_name
        string last_name
        string date_of_birth
        string email UK
        string phone
        string street_address
        string city
        string state
        string postal_code
        string emergency_contact_name
        string emergency_contact_phone
        string registered_at
        string profile_status
    }
    MEMBERSHIP_PLANS {
        int plan_id PK
        string plan_name UK
        string description
        string plan_category
        int monthly_price_cents
        int annual_price_cents
        int max_members
        int signup_commission_cents
        int is_available
    }
    STAFF {
        int staff_id PK
        string first_name
        string last_name
        string email UK
        string role
        string employment_status
    }
    SUBSCRIPTIONS {
        int subscription_id PK
        int plan_id FK
        int primary_member_id FK
        int signup_staff_id FK
        string start_date
        string end_date
        string paid_through_date
        string next_billing_date
        string billing_frequency
        int agreed_price_cents
        string subscription_status
        int auto_renew
        int pending_plan_id FK
        string pending_plan_effective_date
        string created_at
    }
    SUBSCRIPTION_MEMBERS {
        int subscription_member_id PK
        int subscription_id FK
        int member_id FK
        string family_relationship
        string joined_date
        string left_date
    }
    INVOICES {
        int invoice_id PK
        int subscription_id FK
        string billing_period_start
        string billing_period_end
        string issued_date
        string due_date
        int total_cents
        int is_voided
        string created_at
    }
    PAYMENTS {
        int payment_id PK
        int invoice_id FK
        int recorded_by_staff_id FK
        string payment_at
        int amount_cents
        string payment_method
        string transaction_reference UK
        string payment_result
    }
    COMMISSIONS {
        int commission_id PK
        int subscription_id FK,UK
        int staff_id FK
        int amount_cents
        string commission_status
        string created_at
        string earned_at
        string paid_at
    }
    MEMBERSHIP_REQUESTS {
        int request_id PK
        int subscription_id FK
        int requested_by_member_id FK
        string request_type
        int requested_plan_id FK
        string reason
        string request_status
        string submitted_at
        int reviewed_by_staff_id FK
        string reviewed_at
        string effective_date
    }
    CHECK_INS {
        int checkin_id PK
        int member_id FK
        int recorded_by_staff_id FK
        string checkin_at
        string checkout_at
    }
    MEMBERSHIP_PLANS ||--o{ SUBSCRIPTIONS : current_plan
    MEMBERSHIP_PLANS o|--o{ SUBSCRIPTIONS : pending_plan
    MEMBERS ||--o{ SUBSCRIPTIONS : primary_holder
    STAFF ||--o{ SUBSCRIPTIONS : signs_up
    SUBSCRIPTIONS ||--o{ SUBSCRIPTION_MEMBERS : has_roster_entries
    MEMBERS ||--o{ SUBSCRIPTION_MEMBERS : joins_subscription
    SUBSCRIPTIONS ||--o{ INVOICES : billed_by
    INVOICES ||--o{ PAYMENTS : receives_payment_attempts
    STAFF ||--o{ PAYMENTS : records_payments
    SUBSCRIPTIONS ||--o| COMMISSIONS : earns_signup_commission
    STAFF ||--o{ COMMISSIONS : credited_commission
    SUBSCRIPTIONS ||--o{ MEMBERSHIP_REQUESTS : receives_requests
    MEMBERS ||--o{ MEMBERSHIP_REQUESTS : submits_requests
    MEMBERSHIP_PLANS o|--o{ MEMBERSHIP_REQUESTS : target_plan
    STAFF o|--o{ MEMBERSHIP_REQUESTS : reviews_requests
    MEMBERS ||--o{ CHECK_INS : checks_in
    STAFF ||--o{ CHECK_INS : records_checkin
```

## Notation and relationship constraints

Mermaid crow's-foot notation: `||` = exactly one, `o|` = zero or one, and `o{` = zero or many. Each relationship line is read **left entity to right entity** with endpoint cardinalities shown.

- **Required foreign keys:** the child row refers to exactly one parent for each ordinary `||--o{` relationship. The parent may have zero or many child rows.
- **Optional foreign keys:** `Subscriptions.pending_plan_id`, `MembershipRequests.requested_plan_id` and `MembershipRequests.reviewed_by_staff_id` are nullable; the corresponding relationship uses `o|` for the optional parent.
- **One-to-zero-or-one:** one subscription may have zero or one commission record (`Commissions.subscription_id` is unique), but a commission must belong to exactly one subscription.
- **Members and subscriptions:** the many-to-many membership relationship is represented through `SubscriptionMembers` (with join and leave dates). `Subscriptions.primary_member_id` is a **separate** mandatory relationship representing the one primary account holder per subscription.
- **Signup and commission credit:** `Subscriptions.signup_staff_id` names the signup employee. `Commissions.staff_id` names the credited employee and must match the signup employee.
- **Payments:** an invoice can have zero or many payment attempts, including failures, but each attempt belongs to exactly one invoice.
- **Member requests:** a subscription can have zero or many requests; the requester must be its primary holder. A request for cancellation has no target plan; upgrade/downgrade requests must have one. Pending requests have no reviewing employee.
- **Check-ins:** a member and the recording staff employee each have zero or many check-in records; each check-in references exactly one of each.

## Attributes, keys and integrity

The diagram includes all **10 approved tables and their 91 documented attributes**. `PK` indicates primary key, `FK` indicates foreign key, and `UK` indicates a unique key. `FK,UK` on `Commissions.subscription_id` means both constraints. Exact nullability, allowed enums, unique indexes, date formats and CHECK constraints are listed in [Issue #2 specification](entity-attribute-specification.md).

**Important rules not represented by crow's-foot edges alone:**

1. The primary account holder must have a current `SubscriptionMembers` record for the subscription.
2. Enforce plan capacity, one current roster entry per member per subscription, and no overlapping active subscriptions for the same member.
3. A commission is a **single one-time signup commission** earned only after the first successful subscription payment, and it is not reversed on later cancellation/refund.
4. Changes requested by primary account holders require manager approval. Approved plan changes take effect at the next billing date without proration.
5. Billing periods are **inclusive**. Invoice status is calculated from successful payments, voiding and due dates, rather than duplicated as a mutable field.
6. The gym permits a **7-day overdue grace period**. After it ends, unpaid members are blocked from check-in, with no manager override.
7. All amounts use integer cents. Financial/attendance history is retained when profiles are deactivated.
8. `Staff` represents both manager and front-desk roles; simulated login is a teaching UI and is not real authentication.

## Diagram verification

- Ten entity blocks correspond to the ten tables of the approved Issue #2 design; no PlanBenefits table.
- 17 explicitly named foreign-key relationships are shown, including two references from plans to subscriptions and the separate reference from plans to membership requests.
- The diagram is editable as Mermaid source. Open this Markdown page on GitHub to view its rendered diagram, or paste the `.mmd` source into a Mermaid-compatible editor for changes.
- The database CREATE TABLE statements, SQL foreign-key enforcement and runnable tests are **later issues**, not Issue #3.

**Review note:** This is a logical ER diagram with typed attributes, not proof that business constraints have been implemented. No application, database, or test code is changed by this issue.
