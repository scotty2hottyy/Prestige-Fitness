#!/usr/bin/env bash
set -euo pipefail
REPO="scotty2hottyy/Prestige-Fitness"
declare -A NAMES=(
  [M1]="M1 — Database Design"
  [M2]="M2 — Database Implementation"
  [M3]="M3 — Business Logic"
  [M4]="M4 — Application Interfaces"
  [M5]="M5 — Testing & Documentation"
)
declare -A DESCRIPTIONS=(
  [M1]="Scope, role policies, entity definitions, ER diagram, relational schema and business rules."
  [M2]="Python/Flask skeleton, SQLite schema, sample data, five queries and integrity tests."
  [M3]="Members, subscriptions, family management, billing, payments, commissions, requests and attendance."
  [M4]="Five staff UI screens, administration reporting and limited member self-service."
  [M5]="End-to-end tests, query evidence, diagrams, report, README and clean ZIP verification."
)
for key in M1 M2 M3 M4 M5; do
  title="${NAMES[$key]}"
  existing="$(gh api --paginate "repos/$REPO/milestones?state=all&per_page=100" --jq '.[] | .title' | grep -Fx -- "$title" || true)"
  if [[ -z "$existing" ]]; then
    gh api -X POST "repos/$REPO/milestones" -f title="$title" -f description="${DESCRIPTIONS[$key]}" >/dev/null
    printf 'Created: %s\n' "$title"
  else
    printf 'Exists: %s\n' "$title"
  fi
done
while IFS=$'\t' read -r number title; do
  [[ "$title" =~ ^\[(M[1-5])\] ]] || continue
  key="${BASH_REMATCH[1]}"
  gh issue edit "$number" --repo "$REPO" --milestone "${NAMES[$key]}" >/dev/null
  printf 'Assigned #%s -> %s\n' "$number" "$key"
done < <(gh issue list --repo "$REPO" --state all --limit 200 --json number,title --jq '.[] | [.number, .title] | @tsv')
printf '\nMilestones:\n'
gh api "repos/$REPO/milestones?state=all&per_page=100" --jq '.[] | [.number,.title,.open_issues] | @tsv'
