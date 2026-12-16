"""Управление администраторами: только роль owner (и устаревшая admin).

manager не имеет доступа к этим эндпоинтам (403).
"""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Admin
from app.schemas import AdminCreate, AdminListItem, AdminUpdate
from app.security import OWNER_ROLES, hash_password, require_owner

router = APIRouter(
    prefix="/api/admin/admins", tags=["admin"], dependencies=[Depends(require_owner)]
)

Db = Annotated[Session, Depends(get_db)]
Owner = Annotated[Admin, Depends(require_owner)]


def _admin_or_404(db: Session, admin_id: uuid.UUID) -> Admin:
    admin = db.get(Admin, admin_id)
    if admin is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Администратор не найден")
    return admin


def _active_owners(db: Session, exclude_id: uuid.UUID | None = None) -> int:
    stmt = select(func.count()).select_from(Admin).where(
        Admin.is_active.is_(True), Admin.role.in_(OWNER_ROLES)
    )
    if exclude_id is not None:
        stmt = stmt.where(Admin.id != exclude_id)
    return int(db.scalar(stmt) or 0)


@router.get("", response_model=list[AdminListItem])
def list_admins(db: Db):
    stmt = select(Admin).order_by(Admin.created_at.asc(), Admin.email.asc())
    return list(db.scalars(stmt).all())


@router.post("", response_model=AdminListItem, status_code=status.HTTP_201_CREATED)
def create_admin(payload: AdminCreate, db: Db):
    if db.scalar(select(Admin).where(Admin.email == payload.email)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Администратор с таким email уже существует",
        )
    admin = Admin(
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return admin


@router.put("/{admin_id}", response_model=AdminListItem)
def update_admin(admin_id: uuid.UUID, payload: AdminUpdate, db: Db, owner: Owner):
    admin = _admin_or_404(db, admin_id)
    values = payload.model_dump(exclude_unset=True)
    new_role = values.get("role", admin.role)
    new_active = values.get("is_active", admin.is_active)

    # Нельзя разжаловать/отключить самого себя — иначе можно потерять доступ к управлению.
    if admin.id == owner.id and (new_role != admin.role or new_active is not True):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя изменить роль или отключить самого себя",
        )

    was_active_owner = admin.is_active and admin.role in OWNER_ROLES
    stays_active_owner = bool(new_active) and new_role in OWNER_ROLES
    if was_active_owner and not stays_active_owner and _active_owners(db, exclude_id=admin.id) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Должен остаться хотя бы один активный owner",
        )

    admin.role = new_role
    admin.is_active = bool(new_active)
    if values.get("password"):
        admin.password_hash = hash_password(values["password"])
    db.commit()
    db.refresh(admin)
    return admin


@router.delete("/{admin_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_admin(admin_id: uuid.UUID, db: Db, owner: Owner):
    admin = _admin_or_404(db, admin_id)
    if admin.id == owner.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Нельзя удалить самого себя"
        )
    if admin.is_active and admin.role in OWNER_ROLES and _active_owners(db, exclude_id=admin.id) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Должен остаться хотя бы один активный owner",
        )
    db.delete(admin)
    db.commit()
