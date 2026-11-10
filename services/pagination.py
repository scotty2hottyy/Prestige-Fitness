"""Pagination helpers for Prestige Fitness.

Provides uniform pagination metadata, page parsing, and boundary handling
for database-level queries with LIMIT and OFFSET across all database tabs.
"""
from typing import Any, Dict

PER_PAGE = 50


def parse_page_number(raw_page: Any) -> int:
    """Parse page argument from request, safely defaulting to 1 on invalid or non-positive input."""
    if raw_page is None:
        return 1
    try:
        page = int(raw_page)
        return max(1, page)
    except (ValueError, TypeError):
        return 1


def paginate(total_records: int, page: int, per_page: int = PER_PAGE) -> Dict[str, Any]:
    """Calculate pagination metadata with LIMIT and OFFSET.

    Invariants:
    - per_page is 50 records by default.
    - If total_records is 0: total_pages = 1, page = 1, offset = 0.
    - Clamps page to valid range [1, total_pages] when records exist.
    - offset is non-negative and deterministic for SQL LIMIT/OFFSET.
    - page_numbers lists pages 1..total_pages for numbered navigation.
    """
    total = max(0, int(total_records))
    limit = max(1, int(per_page))

    if total == 0:
        total_pages = 1
        current_page = 1
        offset = 0
    else:
        total_pages = (total + limit - 1) // limit
        current_page = max(1, min(page, total_pages))
        offset = (current_page - 1) * limit

    has_prev = current_page > 1
    has_next = current_page < total_pages

    return {
        "total_records": total,
        "total_pages": total_pages,
        "page": current_page,
        "per_page": limit,
        "offset": offset,
        "has_prev": has_prev,
        "has_next": has_next,
        "prev_page": current_page - 1 if has_prev else None,
        "next_page": current_page + 1 if has_next else None,
        "page_numbers": list(range(1, total_pages + 1)),
    }
