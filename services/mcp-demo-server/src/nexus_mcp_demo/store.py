"""SQLite-backed service desk state, partitioned by workspace so tenants sharing the server never see each other."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

STATUSES = ("open", "in_progress", "resolved", "closed")
PRIORITIES = ("low", "medium", "high", "urgent")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    partition TEXT NOT NULL,
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    customer TEXT NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (partition, id)
);
CREATE TABLE IF NOT EXISTS comments (
    partition TEXT NOT NULL,
    ticket_id TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    partition TEXT NOT NULL,
    id TEXT NOT NULL,
    ticket_id TEXT NOT NULL,
    customer TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pull_requests (
    partition TEXT NOT NULL,
    number INTEGER NOT NULL,
    repository TEXT NOT NULL,
    base TEXT NOT NULL,
    branch TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    patch TEXT NOT NULL,
    patch_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (partition, number),
    UNIQUE (partition, repository, branch)
);
CREATE TABLE IF NOT EXISTS partitions (partition TEXT PRIMARY KEY);
"""

# Synthetic demonstration data; customers are fictional companies, not people.
_SEED = [
    (
        "SD-1001",
        "Refund not received after return",
        "The returned item arrived 20 days ago but no refund was issued.",
        "Northwind Traders",
        "high",
        "open",
    ),
    (
        "SD-1002",
        "Card limit too low for supplier payment",
        "A business card was declined for a 6,200 EUR supplier payment.",
        "Contoso Logistics",
        "medium",
        "in_progress",
    ),
    (
        "SD-1003",
        "Duplicate charge on invoice INV-2291",
        "The same invoice was charged twice on the corporate card.",
        "Fabrikam Studios",
        "urgent",
        "open",
    ),
    (
        "SD-1004",
        "Request for travel policy exception",
        "Business class requested for a five-hour flight to a trade fair.",
        "Adventure Works",
        "low",
        "resolved",
    ),
]


class NotFoundError(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class Ticket:
    id: str
    title: str
    description: str
    customer: str
    priority: str
    status: str
    created_at: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "customer": self.customer,
            "priority": self.priority,
            "status": self.status,
            "created_at": self.created_at,
        }


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str = ":memory:") -> None:
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(_SCHEMA)

    def _ensure(self, partition: str) -> None:
        if self._db.execute(
            "SELECT 1 FROM partitions WHERE partition = ?", (partition,)
        ).fetchone():
            return
        self._db.execute("BEGIN")
        self._db.execute("INSERT INTO partitions VALUES (?)", (partition,))
        for row in _SEED:
            self._db.execute(
                "INSERT INTO tickets VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (partition, *row, _now())
            )
        self._db.execute("COMMIT")

    def search(self, partition: str, query: str, status: str | None, limit: int) -> list[Ticket]:
        with self._lock:
            self._ensure(partition)
            sql = "SELECT * FROM tickets WHERE partition = ?"
            params: list[Any] = [partition]
            if query:
                sql += " AND (title LIKE ? OR description LIKE ? OR customer LIKE ?)"
                like = f"%{query}%"
                params += [like, like, like]
            if status:
                sql += " AND status = ?"
                params.append(status)
            sql += " ORDER BY id LIMIT ?"
            params.append(limit)
            return [self._ticket(r) for r in self._db.execute(sql, params).fetchall()]

    def get(self, partition: str, ticket_id: str) -> tuple[Ticket, list[dict[str, str]]]:
        with self._lock:
            self._ensure(partition)
            row = self._db.execute(
                "SELECT * FROM tickets WHERE partition = ? AND id = ?", (partition, ticket_id)
            ).fetchone()
            if row is None:
                raise NotFoundError(f"Ticket {ticket_id} does not exist.")
            comments = [
                {"body": c["body"], "created_at": c["created_at"]}
                for c in self._db.execute(
                    "SELECT body, created_at FROM comments WHERE partition = ? AND ticket_id = ? ORDER BY rowid",
                    (partition, ticket_id),
                )
            ]
            return self._ticket(row), comments

    def add_comment(self, partition: str, ticket_id: str, body: str) -> None:
        with self._lock:
            self._require(partition, ticket_id)
            self._db.execute(
                "INSERT INTO comments VALUES (?, ?, ?, ?)", (partition, ticket_id, body, _now())
            )

    def set_status(self, partition: str, ticket_id: str, status: str) -> Ticket:
        if status not in STATUSES:
            raise ValueError(f"Status must be one of {', '.join(STATUSES)}.")
        with self._lock:
            self._require(partition, ticket_id)
            self._db.execute(
                "UPDATE tickets SET status = ? WHERE partition = ? AND id = ?",
                (status, partition, ticket_id),
            )
            row = self._db.execute(
                "SELECT * FROM tickets WHERE partition = ? AND id = ?", (partition, ticket_id)
            ).fetchone()
            return self._ticket(row)

    def notify(self, partition: str, ticket_id: str, message: str) -> dict[str, str]:
        with self._lock:
            ticket = self._require(partition, ticket_id)
            notification = {
                "id": f"N-{uuid.uuid4().hex[:8]}",
                "ticket_id": ticket_id,
                "customer": ticket.customer,
                "message": message,
                "created_at": _now(),
            }
            self._db.execute(
                "INSERT INTO notifications VALUES (?, ?, ?, ?, ?, ?)",
                (
                    partition,
                    notification["id"],
                    ticket_id,
                    ticket.customer,
                    message,
                    notification["created_at"],
                ),
            )
            return notification

    def notifications(self, partition: str) -> list[dict[str, str]]:
        with self._lock:
            self._ensure(partition)
            return [
                dict(r)
                for r in self._db.execute(
                    "SELECT id, ticket_id, customer, message, created_at FROM notifications "
                    "WHERE partition = ? ORDER BY rowid",
                    (partition,),
                )
            ]

    def delete(self, partition: str, ticket_id: str) -> None:
        with self._lock:
            self._require(partition, ticket_id)
            self._db.execute("BEGIN")
            self._db.execute(
                "DELETE FROM comments WHERE partition = ? AND ticket_id = ?", (partition, ticket_id)
            )
            self._db.execute(
                "DELETE FROM tickets WHERE partition = ? AND id = ?", (partition, ticket_id)
            )
            self._db.execute("COMMIT")

    def _require(self, partition: str, ticket_id: str) -> Ticket:
        self._ensure(partition)
        row = self._db.execute(
            "SELECT * FROM tickets WHERE partition = ? AND id = ?", (partition, ticket_id)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Ticket {ticket_id} does not exist.")
        return self._ticket(row)

    @staticmethod
    def _ticket(row: sqlite3.Row) -> Ticket:
        return Ticket(
            id=row["id"],
            title=row["title"],
            description=row["description"],
            customer=row["customer"],
            priority=row["priority"],
            status=row["status"],
            created_at=row["created_at"],
        )

    # --- demo code hosting ------------------------------------------------------------------------------------

    def create_pull_request(
        self,
        partition: str,
        repository: str,
        base: str,
        branch: str,
        title: str,
        body: str,
        patch: str,
    ) -> tuple[dict[str, Any], bool]:
        """Open a pull request; one per (repository, branch), so a repeated request returns the existing one."""
        digest = hashlib.sha256(patch.encode()).hexdigest()
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM pull_requests WHERE partition = ? AND repository = ? AND branch = ?",
                (partition, repository, branch),
            ).fetchone()
            if row is not None:
                return self._pull(row), False
            number = self._db.execute(
                "SELECT COALESCE(MAX(number), 0) + 1 FROM pull_requests WHERE partition = ?",
                (partition,),
            ).fetchone()[0]
            self._db.execute(
                "INSERT INTO pull_requests VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (partition, number, repository, base, branch, title, body, patch, digest, _now()),
            )
            created = self._db.execute(
                "SELECT * FROM pull_requests WHERE partition = ? AND number = ?",
                (partition, number),
            ).fetchone()
            return self._pull(created), True

    def pull_requests(self, partition: str, repository: str | None) -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT * FROM pull_requests WHERE partition = ?"
            params: list[Any] = [partition]
            if repository:
                sql += " AND repository = ?"
                params.append(repository)
            return [
                self._pull(r, with_patch=False)
                for r in self._db.execute(sql + " ORDER BY number", params)
            ]

    def pull_request(self, partition: str, number: int) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM pull_requests WHERE partition = ? AND number = ?",
                (partition, number),
            ).fetchone()
            if row is None:
                raise NotFoundError(f"Pull request #{number} does not exist.")
            return self._pull(row)

    @staticmethod
    def _pull(row: sqlite3.Row, *, with_patch: bool = True) -> dict[str, Any]:
        data = {
            "number": row["number"],
            "repository": row["repository"],
            "base": row["base"],
            "branch": row["branch"],
            "title": row["title"],
            "body": row["body"],
            "patch_sha256": row["patch_sha256"],
            "files_changed": sorted(
                {
                    line[6:].strip()
                    for line in row["patch"].splitlines()
                    if line.startswith("+++ b/")
                }
            ),
            "created_at": row["created_at"],
            "url": f"demo://code-hosting/{row['repository']}/pulls/{row['number']}",
        }
        if with_patch:
            data["patch"] = row["patch"]
        return data
