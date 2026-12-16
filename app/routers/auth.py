from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Admin
from app.rate_limit import enforce_login_attempt
from app.schemas import AdminOut, LoginIn, TokenOut
from app.security import create_access_token, get_current_admin, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

Db = Annotated[Session, Depends(get_db)]


@router.post("/login", response_model=TokenOut)
def login(payload: LoginIn, db: Db, request: Request):
    enforce_login_attempt(request, payload.email)
    admin = db.scalar(select(Admin).where(Admin.email == payload.email.strip().lower()))
    if admin is None or not admin.is_active or not verify_password(payload.password, admin.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token, expires_in = create_access_token(admin)
    return TokenOut(access_token=token, expires_in=expires_in, admin=AdminOut.model_validate(admin))


@router.get("/me", response_model=AdminOut)
def me(admin: Annotated[Admin, Depends(get_current_admin)]):
    return admin
