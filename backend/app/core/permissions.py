from fastapi import Depends, HTTPException, status

from app.core.dependencies import get_current_user
from app.models.user import User


PERMISSION_FIELDS = {
    "manage_branches": "can_manage_branches",
    "manage_users": "can_manage_users",
    "manage_system_settings": "can_manage_system_settings",
    "manage_exchange_rates": "can_manage_exchange_rates",
    "trade_currency": "can_trade_currency",
    "issue_transfers": "can_issue_transfers",
    "payout_transfers": "can_payout_transfers",
    "view_financial_reports": "can_view_financial_reports",
    "manage_cashboxes": "can_manage_cashboxes",
    "view_customer_documents": "can_view_customer_documents",
    "view_customers": "can_view_customers",
    "manage_customers": "can_manage_customers",
}

# Held by every employee, whatever the account stores: buying and selling currency, and
# everything that a manager does with customers, for those of the own branch.
EMPLOYEE_PERMISSIONS = frozenset(
    {
        "trade_currency",
        "view_customers",
        "manage_customers",
        "view_customer_documents",
    }
)


def has_permission(user: User, permission: str) -> bool:
    if user.role == "manager" or permission in EMPLOYEE_PERMISSIONS:
        return True
    field = PERMISSION_FIELDS.get(permission)
    if field is None:
        raise ValueError(f"Unknown permission: {permission}")
    return bool(getattr(user, field))


def user_permissions(user: User) -> dict[str, bool]:
    return {
        field: has_permission(user, permission)
        for permission, field in PERMISSION_FIELDS.items()
    }


def require_roles(*allowed_roles: str):
    def role_checker(
        current_user: User = Depends(get_current_user),
    ) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this resource",
            )
        return current_user

    return role_checker


require_manager = require_roles("manager")
require_employee = require_roles("employee")
require_authenticated = get_current_user


def require_permission(permission: str):
    def permission_checker(
        current_user: User = Depends(get_current_user),
    ) -> User:
        if not has_permission(current_user, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "You do not have permission to "
                    f"{permission.replace('_', ' ')}"
                ),
            )
        return current_user

    return permission_checker


def require_any_permission(*permissions: str):
    def permission_checker(
        current_user: User = Depends(get_current_user),
    ) -> User:
        if not any(has_permission(current_user, name) for name in permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this resource",
            )
        return current_user

    return permission_checker


require_exchange_rate_manager = require_permission("manage_exchange_rates")
