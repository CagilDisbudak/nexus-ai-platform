"""Enforce approval immutability in PostgreSQL (APR-006).

* Decisions: UPDATE and DELETE are always rejected (append-only history).
* Requests: DELETE is rejected; inserts must start pending and undecided; the payload columns never change;
  ``status`` moves only from ``pending`` to a final state, and the decision columns change only with that
  transition; ``consumed_at`` (with ``consumed_by_service``) is set once, only while approved.

Row-level triggers do not fire for TRUNCATE, which only test teardown uses. Database superusers can still
disable triggers; see docs/security/identity-and-access.md for the documented limitations.
"""

from django.db import migrations

PAYLOAD_COLUMNS = [
    "id",
    "organization_id",
    "workspace_id",
    "action",
    "action_hash",
    "tool",
    "target_resource",
    "arguments",
    "expected_effects",
    "risk_category",
    "evidence",
    "execution_id",
    "agent_key",
    "requested_by_user_id",
    "requested_by_service_account_id",
    "requested_by_api_key_id",
    "requesting_service",
    "required_permission",
    "separation_of_duties",
    "idempotency_key",
    "created_at",
    "expires_at",
]

_PAYLOAD_CHANGED = "\n        OR ".join(
    f"NEW.{column} IS DISTINCT FROM OLD.{column}" for column in PAYLOAD_COLUMNS
)

CREATE_SQL = f"""
CREATE OR REPLACE FUNCTION approvals_decision_prevent_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'approval decisions are append-only: % rejected', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER approvals_decision_immutable
    BEFORE UPDATE OR DELETE ON approvals_approvaldecision
    FOR EACH ROW EXECUTE FUNCTION approvals_decision_prevent_mutation();

CREATE OR REPLACE FUNCTION approvals_request_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'approval requests are immutable: DELETE rejected'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'pending' OR NEW.decided_at IS NOT NULL
           OR NEW.decided_by_user_id IS NOT NULL OR NEW.decision_comment <> ''
           OR NEW.consumed_at IS NOT NULL OR NEW.consumed_by_service <> '' THEN
            RAISE EXCEPTION 'approval requests are immutable: new requests must be pending'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        RETURN NEW;
    END IF;
    IF {_PAYLOAD_CHANGED} THEN
        RAISE EXCEPTION 'approval requests are immutable: payload changes rejected'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        IF OLD.status <> 'pending' OR NEW.status NOT IN
           ('approved', 'rejected', 'changes_requested', 'expired', 'cancelled') THEN
            RAISE EXCEPTION 'approval requests are immutable: status % -> % rejected',
                OLD.status, NEW.status USING ERRCODE = 'insufficient_privilege';
        END IF;
    ELSIF NEW.decided_at IS DISTINCT FROM OLD.decided_at
          OR NEW.decided_by_user_id IS DISTINCT FROM OLD.decided_by_user_id
          OR NEW.decision_comment IS DISTINCT FROM OLD.decision_comment THEN
        RAISE EXCEPTION 'approval requests are immutable: decisions change only with the status'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.consumed_at IS DISTINCT FROM OLD.consumed_at
       OR NEW.consumed_by_service IS DISTINCT FROM OLD.consumed_by_service THEN
        IF OLD.consumed_at IS NOT NULL OR NEW.consumed_at IS NULL
           OR OLD.status <> 'approved' OR NEW.status <> 'approved' THEN
            RAISE EXCEPTION 'approval requests are immutable: consumed once, only after approval'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER approvals_request_immutable
    BEFORE INSERT OR UPDATE OR DELETE ON approvals_approvalrequest
    FOR EACH ROW EXECUTE FUNCTION approvals_request_guard();
"""

DROP_SQL = """
DROP TRIGGER IF EXISTS approvals_request_immutable ON approvals_approvalrequest;
DROP FUNCTION IF EXISTS approvals_request_guard();
DROP TRIGGER IF EXISTS approvals_decision_immutable ON approvals_approvaldecision;
DROP FUNCTION IF EXISTS approvals_decision_prevent_mutation();
"""


class Migration(migrations.Migration):
    dependencies = [("approvals", "0001_initial")]

    operations = [migrations.RunSQL(CREATE_SQL, reverse_sql=DROP_SQL)]
