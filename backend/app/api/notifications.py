from __future__ import annotations

import sqlite3
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.core.security import AuthenticatedUser, get_current_user, get_db_dependency
from app.services.notification_service import (
    get_unread_count,
    list_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def _reject_arbitrary_recipient_params(request: Request) -> None:
    """Strictly forbid client-supplied recipient_user_id / user_id override parameters."""
    for forbidden_key in ("recipient_user_id", "user_id", "recipient_id"):
        if forbidden_key in request.query_params:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Không được phép chỉ định người nhận tùy ý; hệ thống chỉ truy xuất thông báo của tài khoản đang đăng nhập.",
            )


@router.get("")
def get_my_notifications(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    unread_only: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """List paginated newest-first notifications strictly for the authenticated user (all 5 roles isolated)."""
    _reject_arbitrary_recipient_params(request)
    return list_notifications(
        conn,
        user_id=current_user.user_id,
        page=page,
        page_size=page_size,
        unread_only=unread_only,
    )


@router.get("/unread-count")
def get_my_unread_count(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, int]:
    """Return unread notification count strictly for the authenticated user."""
    _reject_arbitrary_recipient_params(request)
    return {"unread_count": get_unread_count(conn, user_id=current_user.user_id)}


@router.patch("/{notification_id}/read")
def mark_my_notification_read(
    notification_id: int,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Mark a single notification as read if and only if owned by the authenticated user."""
    try:
        return mark_notification_read(
            conn,
            notification_id=notification_id,
            user_id=current_user.user_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))


@router.post("/read-all")
def mark_all_my_notifications_read(
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db_dependency),
) -> Dict[str, Any]:
    """Mark all unread notifications belonging to the authenticated user as read."""
    return mark_all_notifications_read(conn, user_id=current_user.user_id)
