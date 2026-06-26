"""FastAPI application entry point for the Upahaar Rewards Platform."""

from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException as FastAPIHTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import traceback

from app.config import settings
from app.core.security import hash_password
from app.core.logging import setup_logging
from app.core.rate_limiter import api_limiter
from app.db.base import Base
from app.db.session import engine, async_session_factory

# Import all models so they are registered with SQLAlchemy
import app.models  # noqa: F401

# Import routers
from app.modules.auth.router import router as auth_router
from app.modules.users.router import router as users_router
from app.modules.bills.router import router as bills_router
from app.modules.wallet.router import router as wallet_router
from app.modules.catalog.router import router as catalog_router
from app.modules.redemptions.router import router as redemptions_router
from app.modules.support.router import router as support_router
from app.modules.admin.router import router as admin_router
from app.modules.notifications.router import router as notifications_router
from app.modules.faq.router import router as faq_router
from app.modules.tasks.router import router as tasks_router

import os


async def init_db():
    """Create all tables and seed default data."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Seed default admin if not exists
    from sqlalchemy import select
    from app.models.admin import Admin

    async with async_session_factory() as session:
        try:
            result = await session.execute(
                select(Admin).where(Admin.email == settings.DEFAULT_ADMIN_EMAIL).limit(1)
            )
            if not result.scalars().first():
                admin = Admin(
                    name="System Admin",
                    email=settings.DEFAULT_ADMIN_EMAIL,
                    password_hash=hash_password(settings.DEFAULT_ADMIN_PASSWORD),
                    role="SUPER_ADMIN",
                    status="ACTIVE",
                )
                session.add(admin)

            # Seed default product categories if empty
            from app.models.product import ProductCategory
            from sqlalchemy import func as sa_func
            cat_count = await session.execute(select(sa_func.count(ProductCategory.id)))
            if cat_count.scalar() == 0:
                categories = [
                    ProductCategory(name="Electronics", icon_url="laptop-outline", display_order=1),
                    ProductCategory(name="Fashion", icon_url="shirt-outline", display_order=2),
                    ProductCategory(name="Food", icon_url="cafe-outline", display_order=3),
                    ProductCategory(name="Lifestyle", icon_url="home-outline", display_order=4),
                    ProductCategory(name="Gift Vouchers", icon_url="gift-outline", display_order=5),
                ]
                for cat in categories:
                    session.add(cat)

            # Seed a sample FAQ if none exist
            from app.models.faq import FAQItem
            faq_count = await session.execute(select(sa_func.count(FAQItem.id)))
            if faq_count.scalar() == 0:
                faqs = [
                    FAQItem(question="How do I earn points?", answer="Earn 1 point for every ₹100 spent on eligible purchases. Simply upload your bills and they will be verified by our team.", category="points", display_order=1),
                    FAQItem(question="How do I redeem my points?", answer="Browse the Rewards Catalog, choose a product, and redeem using your points. Delivery takes 5-7 business days.", category="redemptions", display_order=2),
                    FAQItem(question="How long does bill verification take?", answer="Most bills are verified within 24-48 hours. You'll receive a notification once your points are credited.", category="bills", display_order=3),
                    FAQItem(question="Can I use multiple bills to earn points?", answer="Yes! You can upload as many bills as you want. Each eligible bill earns you points.", category="points", display_order=4),
                    FAQItem(question="What if my bill is rejected?", answer="If your bill is rejected, you'll see the reason in your bill history. You can contact support for further clarification.", category="bills", display_order=5),
                    FAQItem(question="How do I track my redemption order?", answer="Go to Orders in the app to see the status of your redemption. You'll also receive notifications when your order status changes.", category="redemptions", display_order=6),
                ]
                for faq in faqs:
                    session.add(faq)

            await session.commit()
        except Exception as e:
            await session.rollback()
            print(f"[init_db] Warning: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: initialize DB on startup, cleanup on shutdown."""
    setup_logging(debug=settings.DEBUG)
    await init_db()
    print(f"✅ {settings.APP_NAME} backend is ready!")
    print(f"📝 API Docs: http://localhost:8000/docs")
    print(f"🔑 Default Admin: {settings.DEFAULT_ADMIN_EMAIL} / {settings.DEFAULT_ADMIN_PASSWORD}")
    yield
    await engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    description="Contractor Loyalty Rewards Platform API — Built with FastAPI",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS — allow origins from settings
origins = [origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()]
if "*" in origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


# Global exception handler — catches unhandled 500 errors and returns JSON instead of plain 500
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catch unhandled exceptions and return proper JSON.
    Let FastAPI's built-in handler deal with HTTPExceptions so proper
    status codes (401, 404, 409, etc.) are preserved."""
    if isinstance(exc, FastAPIHTTPException):
        raise exc
    error_msg = str(exc) if str(exc) else "An unexpected error occurred"
    tb = traceback.format_exc()
    print(f"[UNHANDLED ERROR] {error_msg}\n{tb}")
    return JSONResponse(
        status_code=500,
        content={"detail": error_msg, "error_type": type(exc).__name__},
    )


# Global rate limiter middleware
@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    """Apply rate limiting to all API requests."""
    if request.url.path.startswith("/api/"):
        client_ip = request.client.host if request.client else "unknown"
        allowed, remaining, reset_in = api_limiter.check(f"api:{client_ip}")
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded. Please try again later."},
                headers={"Retry-After": str(reset_in)},
            )
    response = await call_next(request)
    return response


# Create upload directory
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)

# Serve uploaded files statically
try:
    app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")
except Exception:
    pass

# Include routers
prefix = settings.API_PREFIX
app.include_router(auth_router, prefix=prefix)
app.include_router(users_router, prefix=prefix)
app.include_router(bills_router, prefix=prefix)
app.include_router(wallet_router, prefix=prefix)
app.include_router(catalog_router, prefix=prefix)
app.include_router(redemptions_router, prefix=prefix)
app.include_router(support_router, prefix=prefix)
app.include_router(admin_router, prefix=prefix)
app.include_router(notifications_router, prefix=prefix)
app.include_router(faq_router, prefix=prefix)
app.include_router(tasks_router, prefix=prefix)


@app.get("/")
async def root():
    return {
        "name": settings.APP_NAME,
        "version": "1.0.0",
        "docs": "/docs",
        "endpoints": {
            "auth": f"{prefix}/auth/*",
            "users": f"{prefix}/users/*",
            "bills": f"{prefix}/bills/*",
            "wallet": f"{prefix}/wallet/*",
            "catalog": f"{prefix}/catalog/*",
            "redemptions": f"{prefix}/redemptions/*",
            "support": f"{prefix}/support/*",
            "notifications": f"{prefix}/notifications/*",
            "faq": f"{prefix}/faq/*",
            "tasks": f"{prefix}/tasks/*",
            "admin": f"{prefix}/admin/*",
        },
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy", "version": "1.0.0"}


@app.post("/admin/init-db")
async def manual_init_db():
    """Manually trigger database initialization (create tables + seed data)."""
    try:
        await init_db()
        return {"message": "Database initialized successfully"}
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"detail": f"Database initialization failed: {str(e)}"},
        )
