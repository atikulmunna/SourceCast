import uuid
from typing import Annotated

from fastapi import Depends, Request
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import CredentialsException
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.user import User

# ── Typed dependency aliases ───────────────────────────────────────────────────
DBDep = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    request: Request,
    db: DBDep,
) -> User:
    """
    Extract and validate the JWT Bearer token from the Authorization header.
    Returns the authenticated User ORM object.
    """
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise CredentialsException("Missing or invalid Authorization header")

    token = auth_header.split(" ", 1)[1]
    try:
        payload = decode_access_token(token)
        user_id_str: str | None = payload.get("sub")
        if not user_id_str:
            raise CredentialsException()
        user_id = uuid.UUID(user_id_str)
    except (JWTError, ValueError):
        raise CredentialsException()

    user = await db.scalar(select(User).where(User.id == user_id))
    # 401 rather than 404 or 403: the token no longer names a usable account,
    # so the client should sign out (its refresh also refuses these accounts).
    if user is None:
        raise CredentialsException("This account no longer exists.")
    if not user.is_active:
        raise CredentialsException("This account is disabled.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
