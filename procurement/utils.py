from decimal import Decimal
from rest_framework.exceptions import PermissionDenied
from core.models import UserProfile
from core.permissions import get_user_department, get_user_role
from procurement.models import (
    ProcurementAuditLog,
    ProcurementNotification,
    WorkflowHistory,
)


def format_indian_number(value) -> str:
    """Format a number in the Indian numbering system, e.g. 125000.00 -> 1,25,000.00."""
    try:
        dec = Decimal(str(value or "0")).quantize(Decimal("0.01"))
    except Exception:
        dec = Decimal("0.00")
    sign = "-" if dec < 0 else ""
    dec = abs(dec)
    int_part, frac_part = f"{dec:.2f}".split(".")
    if len(int_part) <= 3:
        grouped = int_part
    else:
        last_three = int_part[-3:]
        rest = int_part[:-3]
        parts = []
        while len(rest) > 2:
            parts.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            parts.append(rest)
        parts.reverse()
        grouped = ",".join(parts) + "," + last_three
    return f"{sign}{grouped}.{frac_part}"


def format_inr(value) -> str:
    return f"₹{format_indian_number(value)}"


def log_audit(
    *,
    pr=None,
    actor=None,
    action: str,
    stage: int = None,
    entity_type: str = "",
    entity_id: int = None,
    details: dict = None,
    remarks: str = "",
):
    ProcurementAuditLog.objects.create(
        purchase_requisition=pr,
        actor=actor,
        actor_role=get_user_role(actor) if actor else "",
        action=action,
        stage=stage,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
        remarks=remarks or "",
    )


def log_workflow(
    *,
    pr,
    from_stage: int,
    to_stage: int,
    from_status: str,
    to_status: str,
    action: str,
    actor=None,
    remarks: str = "",
):
    WorkflowHistory.objects.create(
        purchase_requisition=pr,
        from_stage=from_stage,
        to_stage=to_stage,
        from_status=from_status,
        to_status=to_status,
        action=action,
        actor=actor,
        actor_role=get_user_role(actor) if actor else "",
        remarks=remarks or "",
    )


def notify_role(
    *,
    target_role: str = "",
    target_department: str = "",
    recipient=None,
    pr=None,
    title: str,
    message: str,
    severity: str = "info",
):
    ProcurementNotification.objects.create(
        recipient=recipient,
        target_role=target_role,
        target_department=target_department,
        purchase_requisition=pr,
        title=title,
        message=message,
        severity=severity,
    )


def assert_pr_access(user, pr, *, for_action: str = "view"):
    """
    Enforces strict RBAC isolation on PurchaseRequisition and all child resources:
      - ADMIN_LITE: always 403
      - PROCUREMENT_OFFICER: 403 on unassigned PRs
      - HOD: 403 on PRs outside their department
      - REQUESTER: 403 on PRs not created by them
    """
    role = get_user_role(user)
    if role == UserProfile.ROLE_ADMIN_LITE:
        raise PermissionDenied("ADMIN_LITE is restricted from all Procurement endpoints.")
    if role == UserProfile.ROLE_ADMIN:
        return
    if role == UserProfile.ROLE_PROCUREMENT_OFFICER:
        if pr.assigned_officer_id != user.id:
            raise PermissionDenied("Access denied: This PR is not assigned to you.")
        return
    if role == UserProfile.ROLE_HOD:
        user_dept = get_user_department(user).lower()
        if not user_dept or pr.department.strip().lower() != user_dept:
            raise PermissionDenied("Access denied: HOD access is scoped to your own department.")
        return
    if role == UserProfile.ROLE_REQUESTER:
        if pr.requester_id != user.id:
            raise PermissionDenied("Access denied: Requesters can only access their own PRs.")
        return
    if role == UserProfile.ROLE_PROCUREMENT_HEAD:
        if pr.current_stage < 3 and not pr.assignments.exists():
            raise PermissionDenied("Access denied: Procurement Head views HOD-approved PRs (Stage 3+).")
        return
    if role in {
        UserProfile.ROLE_ACCOUNTANT,
        UserProfile.ROLE_STORE_USER,
    }:
        return
    raise PermissionDenied("Access denied.")
