from rest_framework.permissions import BasePermission


class IsHostOrAdmin(BasePermission):
    """Allow access only to the reservation host or an ADMIN user."""

    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False
        return request.user.role == 'ADMIN' or obj.host_id == request.user.id
