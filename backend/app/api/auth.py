from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.permissions import require_manager, require_employee
from app.core.tokens import (
    rotate_refresh_token,
    RefreshTokenReuseError,
)
from app.core.security import create_access_token
from app.services.token_service import revoke_refresh_token
from app.models.user import User
from app.db.session import get_db
from app.schemas.refresh import RefreshRequest
from app.schemas.auth import LoginRequest
from app.services.auth_service import (
    authenticate_user,
    AuthenticationError,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/login")
def login(
    credentials: LoginRequest,
    db: Session = Depends(get_db),
):
    try:
        return authenticate_user(
            db=db,
            username=credentials.username,
            password=credentials.password,
        )

    except AuthenticationError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )


@router.get("/me")
def get_me(
    current_user: User = Depends(get_current_user),
):
    return {
        "user_id": current_user.user_id,
        "username": current_user.username,
        "role": current_user.role,
        "branch_id": current_user.branch_id,
    }


@router.get("/test/manager")
def manager_test(
    current_user: User = Depends(require_manager),
):
    return {"message": "Manager access granted"}


@router.get("/test/employee")
def employee_test(
    current_user: User = Depends(require_employee),
):
    return {"message": "Employee access granted"}


@router.post("/refresh")
def refresh_access_token(
    credentials: RefreshRequest,
    db: Session = Depends(get_db),
):
    try:
        user, new_refresh_token, session_id = rotate_refresh_token(
            db=db,
            raw_token=credentials.refresh_token,
        )

        new_access_token = create_access_token(
            user_id=user.user_id,
            role=user.role,
            branch_id=user.branch_id,
            session_id=session_id,
        )

        db.commit()

        return {
            "access_token": new_access_token,
            "refresh_token": new_refresh_token,
            "token_type": "bearer",
        }

    except RefreshTokenReuseError:
        # Persist session revocation before returning 401.
        try:
            db.commit()
        except Exception:
            db.rollback()
            raise

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session revoked due to refresh token reuse",
        )

    except ValueError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    except Exception:
        db.rollback()
        raise


@router.post("/logout")
def logout(
    credentials: RefreshRequest,
    db: Session = Depends(get_db),
):
    try:
        revoke_refresh_token(
            db=db,
            raw_token=credentials.refresh_token,
        )

        db.commit()

        return {"message": "Logged out successfully"}

    except Exception:
        db.rollback()
        raise
