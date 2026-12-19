from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.permissions import has_permission, require_permission
from app.db.session import get_db
from app.models.branch import Branch
from app.models.user import User
from app.schemas.branch import (
    BranchCreate,
    BranchResponse,
    BranchStatusUpdate,
    BranchUpdate,
)
from app.services import branch_service


router = APIRouter(prefix="/api/branches", tags=["Branches"])


@router.get("", response_model=list[BranchResponse])
def list_branches(
    active: bool | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if active is False and not has_permission(current_user, "manage_branches"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only managers can list inactive branches",
        )
    return branch_service.list_branches(
        db,
        active=active,
        include_inactive=has_permission(current_user, "manage_branches"),
    )


@router.get("/{branch_id}", response_model=BranchResponse)
def get_branch(
    branch_id: int = Path(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    branch = branch_service.get_branch(db, branch_id)
    if branch is None or (
        not branch.is_active and current_user.role != "manager"
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Branch not found",
        )
    return branch_service.serialize_branch(db, branch)


@router.post(
    "",
    response_model=BranchResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_branch(
    payload: BranchCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_branches")),
):
    return branch_service.create_branch(
        db,
        values=payload.model_dump(),
        actor=current_user,
        ip_address=request.client.host if request.client else None,
    )


@router.patch("/{branch_id}", response_model=BranchResponse)
def patch_branch(
    payload: BranchUpdate,
    request: Request,
    branch_id: int = Path(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_branches")),
):
    branch = db.execute(
        select(Branch).where(Branch.branch_id == branch_id).with_for_update()
    ).scalar_one_or_none()
    if branch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Branch not found",
        )
    return branch_service.update_branch(
        db,
        branch=branch,
        changes=payload.model_dump(exclude_unset=True),
        actor=current_user,
        ip_address=request.client.host if request.client else None,
    )


@router.patch("/{branch_id}/status", response_model=BranchResponse)
def patch_branch_status(
    payload: BranchStatusUpdate,
    request: Request,
    branch_id: int = Path(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("manage_branches")),
):
    branch = db.execute(
        select(Branch).where(Branch.branch_id == branch_id).with_for_update()
    ).scalar_one_or_none()
    if branch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Branch not found",
        )

    try:
        return branch_service.update_branch_status(
            db,
            branch=branch,
            is_active=payload.is_active,
            actor=current_user,
            ip_address=request.client.host if request.client else None,
        )
    except ValueError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error

