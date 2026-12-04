from rest_framework.permissions import BasePermission, SAFE_METHODS
from core.models import UserProfile


def get_user_role(user) -> str:
    if not user or not user.is_authenticated:
        return ""
    if hasattr(user, "profile"):
        return user.profile.role
    if user.is_superuser:
        return UserProfile.ROLE_ADMIN
    return UserProfile.ROLE_REQUESTER


def get_user_department(user) -> str:
    if not user or not user.is_authenticated:
        return ""
    if hasattr(user, "profile"):
        return (user.profile.department or "").strip()
    return ""


class RolePermission(BasePermission):
    """
    Base role permission helper. Subclasses or views define `allowed_roles`
    or `read_roles` / `write_roles`.
    """
    allowed_roles = None

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        role = get_user_role(request.user)
        roles = getattr(view, "allowed_roles", self.allowed_roles)
        if request.method in SAFE_METHODS:
            read_roles = getattr(view, "read_roles", roles)
            if read_roles is not None:
                return role in read_roles
        else:
            write_roles = getattr(view, "write_roles", roles)
            if write_roles is not None:
                return role in write_roles
        return True


class BlockAdminLiteFromProcurement(BasePermission):
    """
    Strictly blocks ADMIN_LITE from ALL /api/procurement/* endpoints (returns 403 Forbidden).
    """
    message = "Access denied: ADMIN_LITE role is restricted from Procurement Management endpoints."

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        role = get_user_role(request.user)
        return role != UserProfile.ROLE_ADMIN_LITE
