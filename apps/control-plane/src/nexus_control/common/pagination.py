"""Pagination styles shared by list endpoints."""

from __future__ import annotations

from rest_framework.pagination import CursorPagination, LimitOffsetPagination


class StandardLimitOffsetPagination(LimitOffsetPagination):
    default_limit = 50
    max_limit = 200


class TimeOrderedCursorPagination(CursorPagination):
    """Cursor pagination over UUIDv7 primary keys (unique and time-ordered, so cursors are exact)."""

    ordering = "-id"
    page_size = 50
    page_size_query_param = "limit"
    max_page_size = 200
