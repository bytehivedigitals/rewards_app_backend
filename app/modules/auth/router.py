"""Authentication endpoints — register, login, logout, OTP, refresh with token revocation."""

from datetime import datetime, timezone
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import email as email_service
from app.core import notify as notify_service

from app.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.core.exceptions import DuplicateError, NotFoundError, UnauthorizedError
from app.core.rate_limiter import auth_limiter
from app.db.session import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.models.admin import Admin
from app.models.extra import RefreshToken
from app.modules.auth.schemas import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    RefreshTokenRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    OTPRequest,
    OTPVerifyRequest,
)

import hashlib
import random
import uuid

router = APIRouter(prefix="/auth", tags=["Authentication"])


async def _store_refresh_token(
    db: AsyncSession,
    user_id: str,
    token: str,
    role: str,
    ip_address: str = None,
    user_agent: str = None,
) -> None:
    """Store a refresh token hash in the database for revocation support."""
    from datetime import timedelta
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(days=30)

    rt = RefreshToken(
        user_id=str(user_id),
        token_hash=token_hash,
        role=role,
        expires_at=expires_at,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.add(rt)


async def _revoke_refresh_token(db: AsyncSession, token: str) -> bool:
    """Revoke a refresh token by its hash."""
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    result = await db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash, RefreshToken.is_revoked == False)
    )
    rt = result.scalar_one_or_none()
    if not rt:
        return False
    rt.is_revoked = True
    return True


async def _revoke_all_user_tokens(db: AsyncSession, user_id: str) -> int:
    """Revoke all active refresh tokens for a user."""
    result = await db.execute(
        select(RefreshToken).where(RefreshToken.user_id == str(user_id), RefreshToken.is_revoked == False)
    )
    tokens = result.scalars().all()
    count = 0
    for rt in tokens:
        rt.is_revoked = True
        count += 1
    return count


def _check_rate_limit(identifier: str) -> None:
    """Check rate limit and raise if exceeded."""
    allowed, remaining, reset_in = auth_limiter.check(identifier)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many requests. Please try again in {reset_in} seconds.",
            headers={"Retry-After": str(reset_in)},
        )


# ── Register ─────────────────────────────────────────────────────────

@router.post("/register", response_model=TokenResponse)
async def register(req: RegisterRequest, request: Request,
                   background_tasks: BackgroundTasks,
                   db: AsyncSession = Depends(get_db)):
    """Register a new contractor account."""
    _check_rate_limit(f"register:{request.client.host if request.client else 'unknown'}")

    # Check if phone already exists
    existing = await db.execute(select(User).where(User.phone == req.phone))
    if existing.scalar_one_or_none():
        raise DuplicateError("Phone number already registered")

    # Check if email already exists
    if req.email:
        existing_email = await db.execute(select(User).where(User.email == req.email))
        if existing_email.scalar_one_or_none():
            raise DuplicateError("Email already registered")

    # Generate unique referral code
    referral_code = f"REF{uuid.uuid4().hex[:8].upper()}"

    user = User(
        full_name=req.full_name,
        email=req.email,
        phone=req.phone,
        business_name=req.business_name,
        password_hash=hash_password(req.password),
        referral_code=referral_code,
    )
    db.add(user)
    await db.flush()

    access_token = create_access_token(user.id, "CONTRACTOR")
    refresh_token_str = create_refresh_token(user.id, "CONTRACTOR")

    # Store refresh token for revocation support
    await _store_refresh_token(
        db=db,
        user_id=str(user.id),
        token=refresh_token_str,
        role="CONTRACTOR",
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )

    # Welcome notification — in-app + email + push (push will queue once the
    # app registers an FCM token)
    subject, html = email_service.welcome_email(user.full_name, user.referral_code)
    await notify_service.notify_user(
        db, background_tasks, user,
        title=f"Welcome to {settings.APP_NAME}! 🎉",
        body=f"Hi {user.full_name}, welcome aboard! Upload your first bill to start earning points.",
        ntype="WELCOME",
        email_subject=subject,
        email_html=html,
    )
    # Admin alert — new signup
    await notify_service.notify_admin_email(
        background_tasks,
        subject=f"New signup — {user.full_name}",
        html=email_service.render_email(
            "New signup",
            "New user registered 👋",
            f"<p>A new contractor just joined {settings.APP_NAME}.</p>"
            f"<p style=\"background:#f3f4f6;padding:16px;border-radius:8px;\">"
            f"<strong>Name:</strong> {user.full_name}<br>"
            f"<strong>Email:</strong> {user.email or '—'}<br>"
            f"<strong>Phone:</strong> {user.phone}<br>"
            f"<strong>Referral code:</strong> {user.referral_code}</p>",
        ),
    )

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token_str,
        user={
            "id": str(user.id),
            "full_name": user.full_name,
            "email": user.email,
            "phone": user.phone,
            "points_balance": user.points_balance,
            "referral_code": user.referral_code,
            "role": "CONTRACTOR",
        },
    )


# ── Login ────────────────────────────────────────────────────────────

@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest, request: Request,
                background_tasks: BackgroundTasks,
                db: AsyncSession = Depends(get_db)):
    """Login with email and password (for both contractors and admins)."""
    _check_rate_limit(f"login:{req.email}")

    # Check users
    result = await db.execute(select(User).where(User.email == req.email))
    user = result.scalar_one_or_none()

    if user and user.password_hash and verify_password(req.password, user.password_hash):
        if user.status == "BANNED":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Account is banned. Reason: {user.ban_reason or 'Contact support.'}",
            )

        access_token = create_access_token(user.id, "CONTRACTOR")
        refresh_token_str = create_refresh_token(user.id, "CONTRACTOR")

        await _store_refresh_token(
            db=db, user_id=str(user.id), token=refresh_token_str, role="CONTRACTOR",
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )

        # Welcome back — email + push + in-app
        subject, html = email_service.welcome_back_email(user.full_name, user.points_balance)
        await notify_service.notify_user(
            db, background_tasks, user,
            title=f"Welcome back, {user.full_name}! 👋",
            body=f"You have {user.points_balance:,} points in your wallet. Keep uploading bills to earn more!",
            ntype="WELCOME_BACK",
            email_subject=subject,
            email_html=html,
        )

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token_str,
            user={
                "id": str(user.id),
                "full_name": user.full_name,
                "email": user.email,
                "phone": user.phone,
                "points_balance": user.points_balance,
                "role": "CONTRACTOR",
            },
        )

    # Check admins
    result = await db.execute(select(Admin).where(Admin.email == req.email))
    admin = result.scalar_one_or_none()
    if admin and verify_password(req.password, admin.password_hash):
        access_token = create_access_token(admin.id, admin.role)
        refresh_token_str = create_refresh_token(admin.id, admin.role)

        await _store_refresh_token(
            db=db, user_id=str(admin.id), token=refresh_token_str, role=admin.role,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token_str,
            user={
                "id": str(admin.id),
                "full_name": admin.name,
                "email": admin.email,
                "role": admin.role,
            },
        )

    raise UnauthorizedError("Invalid email or password")


# ── Refresh ──────────────────────────────────────────────────────────

@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(req: RefreshTokenRequest, db: AsyncSession = Depends(get_db)):
    """Refresh an access token using a refresh token (with revocation check)."""
    # Check if the refresh token has been revoked
    token_hash = hashlib.sha256(req.refresh_token.encode()).hexdigest()
    stored = await db.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash == token_hash,
            RefreshToken.is_revoked == False,
        )
    )
    rt = stored.scalar_one_or_none()
    if not rt:
        raise UnauthorizedError("Refresh token has been revoked or does not exist")

    try:
        payload = decode_token(req.refresh_token)
        if payload.get("type") != "refresh":
            raise UnauthorizedError("Invalid token type")
    except ValueError:
        raise UnauthorizedError("Invalid or expired refresh token")

    # Revoke the old refresh token (token rotation)
    rt.is_revoked = True

    user_id = payload.get("sub")
    role = payload.get("role", "CONTRACTOR")

    new_access = create_access_token(user_id, role)
    new_refresh = create_refresh_token(user_id, role)

    # Store the new refresh token
    await _store_refresh_token(db=db, user_id=user_id, token=new_refresh, role=role)

    # Fetch user info
    if role == "CONTRACTOR":
        result = await db.execute(select(User).where(User.id == user_id))
        user_obj = result.scalar_one_or_none()
        user_data = {
            "id": str(user_obj.id),
            "full_name": user_obj.full_name,
            "email": user_obj.email,
            "role": "CONTRACTOR",
            "points_balance": user_obj.points_balance,
        } if user_obj else {"id": user_id, "role": role}
    else:
        result = await db.execute(select(Admin).where(Admin.id == user_id))
        admin_obj = result.scalar_one_or_none()
        user_data = {
            "id": str(admin_obj.id),
            "full_name": admin_obj.name,
            "email": admin_obj.email,
            "role": admin_obj.role,
        } if admin_obj else {"id": user_id, "role": role}

    return TokenResponse(
        access_token=new_access,
        refresh_token=new_refresh,
        user=user_data,
    )


# ── Logout ───────────────────────────────────────────────────────────

@router.post("/logout")
async def logout(
    request: Request,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Logout — revoke the current user's refresh token.

    Send the refresh token in the request body or as a header.
    """
    # Try to get refresh token from body or header
    refresh_token_value = None
    if request.headers.get("content-type") == "application/json":
        try:
            body = await request.json()
            refresh_token_value = body.get("refresh_token")
        except Exception:
            pass

    if not refresh_token_value:
        refresh_token_value = request.headers.get("X-Refresh-Token")

    if refresh_token_value:
        revoked = await _revoke_refresh_token(db, refresh_token_value)
        if revoked:
            return {"message": "Logged out successfully", "revoked": True}
        return {"message": "Token not found or already revoked", "revoked": False}

    # If no specific token provided, revoke all tokens for this user
    count = await _revoke_all_user_tokens(db, current_user["id"])
    return {"message": f"Logged out from all sessions ({count} tokens revoked)", "revoked": count}


# ── OTP ──────────────────────────────────────────────────────────────

@router.post("/request-otp")
async def request_otp(req: OTPRequest, request: Request):
    """Request OTP for phone verification (simulated with rate limiting)."""
    _check_rate_limit(f"otp:{req.phone}")

    # In production, integrate with Twilio/MSG91 here
    from app.core.otp import generate_otp
    otp = generate_otp(req.phone)
    print(f"[SMS] Sending OTP {otp} to {req.phone}")
    return {"message": "OTP sent successfully", "expires_in": 300}


@router.post("/verify-otp")
async def verify_otp(req: OTPVerifyRequest, db: AsyncSession = Depends(get_db)):
    """Verify OTP and return tokens."""
    _check_rate_limit(f"verify_otp:{req.phone}")

    # Verify with the OTP service
    from app.core.otp import verify_otp as otp_verify
    if not otp_verify(req.phone, req.otp):
        raise UnauthorizedError("Invalid or expired OTP")

    result = await db.execute(select(User).where(User.phone == req.phone))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError("User not found with this phone number")

    access_token = create_access_token(user.id, "CONTRACTOR")
    refresh_token_str = create_refresh_token(user.id, "CONTRACTOR")

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token_str,
        user={
            "id": str(user.id),
            "full_name": user.full_name,
            "email": user.email,
            "phone": user.phone,
            "points_balance": user.points_balance,
            "role": "CONTRACTOR",
        },
    )


# ── Password Reset ───────────────────────────────────────────────────

@router.post("/forgot-password")
async def forgot_password(req: ForgotPasswordRequest, request: Request):
    """Request password reset (simulated)."""
    _check_rate_limit(f"forgot_password:{req.email}")
    print(f"[Password Reset] Token generated for {req.email}")
    reset_token = create_access_token(req.email, "CONTRACTOR")
    return {"message": "Password reset link sent", "reset_token": reset_token}


@router.post("/reset-password")
async def reset_password(req: ResetPasswordRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """Reset password using reset token."""
    _check_rate_limit(f"reset_password:{req.token[:16]}")
    
    try:
        payload = decode_token(req.token)
        email = payload.get("sub")
    except ValueError:
        raise UnauthorizedError("Invalid or expired reset token")

    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError("User not found")

    user.password_hash = hash_password(req.password)

    # Revoke all existing refresh tokens after password reset
    await _revoke_all_user_tokens(db, user.id)

    return {"message": "Password reset successfully"}
