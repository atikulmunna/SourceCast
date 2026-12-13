import asyncio
import functools
import secrets
import uuid
from datetime import datetime, timezone

from fastapi import Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    ConflictException,
    CredentialsException,
    ForbiddenException,
)
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    refresh_token_expiry,
    verify_password,
)
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.schemas.auth import RegisterRequest, UserOut


@functools.cache
def dummy_password_hash() -> str:
    """A bcrypt hash of a random password, made like real users' hashes.

    Sign-in checks it when no account has the email, so an unknown email takes
    as long as a wrong password and the timing does not reveal which accounts
    exist. Made once, on first use, so startup does not pay for it.
    """
    return hash_password(secrets.token_urlsafe(32))


class AuthService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def register(self, data: RegisterRequest) -> UserOut:
        # Check duplicate email
        result = await self.db.execute(select(User).where(User.email == data.email))
        if result.scalar_one_or_none():
            raise ConflictException("Email already registered")

        # bcrypt is slow by design, so it runs off the event loop.
        password_hash = await asyncio.to_thread(hash_password, data.password)
        user = User(
            email=data.email,
            name=data.name,
            password_hash=password_hash,
            role="USER",
        )
        self.db.add(user)
        await self.db.commit()
        await self.db.refresh(user)
        return UserOut.model_validate(user)

    async def login(
        self, email: str, password: str, request: Request | None = None
    ) -> tuple[str, str, UserOut]:
        """
        Returns (access_token, raw_refresh_token, user).
        Caller is responsible for setting the cookie.
        """
        result = await self.db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()

        # bcrypt is slow by design, so it runs off the event loop. It runs for an
        # unknown email too, against a dummy hash, so both take as long.
        password_hash = user.password_hash if user else dummy_password_hash()
        password_ok = await asyncio.to_thread(verify_password, password, password_hash)
        if not user or not password_ok:
            raise CredentialsException("Invalid email or password")
        if not user.is_active:
            raise ForbiddenException("Account is disabled")

        access_token = create_access_token(str(user.id))
        raw_refresh = generate_refresh_token()

        rt = RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh),
            expires_at=refresh_token_expiry(),
            user_agent=request.headers.get("user-agent") if request else None,
            ip_address=str(request.client.host) if request and request.client else None,
        )
        self.db.add(rt)
        await self.db.commit()

        return access_token, raw_refresh, UserOut.model_validate(user)

    async def refresh(self, raw_token: str, request: Request | None = None) -> tuple[str, str]:
        """
        Validate refresh token, rotate it, return (new_access_token, new_raw_refresh_token).
        """
        now = datetime.now(timezone.utc)
        # One indexed lookup by hash. Tokens are 64 random bytes, so the SHA-256
        # hash reveals nothing and needs no constant-time comparison.
        result = await self.db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
        )
        matched = result.scalar_one_or_none()
        if not matched or matched.revoked_at is not None or matched.expires_at <= now:
            raise CredentialsException("Invalid or expired refresh token")

        # Get user
        result = await self.db.execute(select(User).where(User.id == matched.user_id))
        user = result.scalar_one_or_none()
        if not user or not user.is_active:
            raise CredentialsException("User not found or inactive")

        # Issue new tokens (rotation)
        new_access = create_access_token(str(user.id))
        new_raw_refresh = generate_refresh_token()

        new_rt = RefreshToken(
            id=uuid.uuid4(),
            user_id=user.id,
            token_hash=hash_refresh_token(new_raw_refresh),
            expires_at=refresh_token_expiry(),
            user_agent=request.headers.get("user-agent") if request else None,
            ip_address=str(request.client.host) if request and request.client else None,
        )
        self.db.add(new_rt)

        # Revoke the old token only if it is still unused, and record the rotation.
        # Two requests racing with one token both reach this point; the row lock
        # lets one win and the other match nothing, so a token is never used twice.
        revoked = await self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.id == matched.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now, replaced_by_token_id=new_rt.id)
            .execution_options(synchronize_session=False)
        )
        if revoked.rowcount != 1:
            await self.db.rollback()
            raise CredentialsException("Invalid or expired refresh token")

        await self.db.commit()
        return new_access, new_raw_refresh

    async def logout(self, raw_token: str) -> None:
        """Revoke a specific refresh token."""
        await self.db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.token_hash == hash_refresh_token(raw_token),
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(timezone.utc))
            .execution_options(synchronize_session=False)
        )
        await self.db.commit()

    async def logout_all(self, user_id: uuid.UUID) -> None:
        """Revoke all active refresh tokens for a user."""
        result = await self.db.execute(
            select(RefreshToken).where(
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
            )
        )
        tokens = result.scalars().all()
        now = datetime.now(timezone.utc)
        for token in tokens:
            token.revoked_at = now
        await self.db.commit()
