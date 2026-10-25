"""FastAPI application entry point for the Upahaar Rewards Platform."""

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, HTTPException as FastAPIHTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
import traceback

from app.config import settings
from app.core.permissions import require_super_admin
from app.core.security import hash_password
from app.core.logging import setup_logging
from app.core.rate_limiter import api_limiter, get_client_ip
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

logger = logging.getLogger("upahaar.startup")

_READY_CACHE_SECONDS = 5.0
_ready_checked_at = 0.0
_ready_ok = False
_ready_lock = asyncio.Lock()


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
                weak_password = (
                    settings.DEFAULT_ADMIN_PASSWORD in {"", "Admin@123456"}
                    or settings.DEFAULT_ADMIN_PASSWORD.startswith("change-")
                )
                if weak_password:
                    logger.warning(
                        "Skipping default admin seed: set a strong DEFAULT_ADMIN_PASSWORD first"
                    )
                else:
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

            # Seed expanded FAQs with all 6 categories expected by the mobile app
            from app.models.faq import FAQItem
            faq_count = await session.execute(select(sa_func.count(FAQItem.id)))
            if faq_count.scalar() == 0:
                faqs = [
                    FAQItem(question="How do I earn points?", answer="You earn 1 point for every ₹100 spent on purchases. Bonus points are awarded based on your loyalty tier, active offers, and streak bonuses. Refer friends to earn 100 additional points per referral.", category="Points & Rewards", display_order=1),
                    FAQItem(question="Do my points expire?", answer="Points expire 6 months from the date they were earned. You can check your expiring points in the Wallet section. We send reminders before points expire so you can redeem them in time.", category="Points & Rewards", display_order=2),
                    FAQItem(question="How do I check my points balance?", answer="Your current points balance is displayed on the Home screen dashboard and in the Wallet section. You can also view your complete points history with filters by date and type.", category="Points & Rewards", display_order=3),
                    FAQItem(question="How do I redeem my points?", answer="Browse the Rewards Catalog, select a product you like, and tap 'Redeem Now'. Confirm your shipping address and the points will be deducted from your balance. Your order will be processed within 24 hours.", category="Redemption", display_order=4),
                    FAQItem(question="Can I cancel a redemption order?", answer="Orders in 'Processing' status can be cancelled within 24 hours. Once an order has been shipped, it cannot be cancelled. Contact support for assistance with cancellations.", category="Redemption", display_order=5),
                    FAQItem(question="How long does delivery take?", answer="Standard delivery takes 5-7 business days. You can track your order status in the Orders tab. Premium members may be eligible for express shipping.", category="Redemption", display_order=6),
                    FAQItem(question="How do I update my profile?", answer="Go to Profile → Edit Profile. You can update your name, email, profile picture, and other personal details. Changes are saved instantly.", category="Account & Profile", display_order=7),
                    FAQItem(question="How do I change my password?", answer="Go to Profile → Change Password. Enter your current password followed by your new password. Make sure your new password is at least 8 characters with a mix of letters and numbers.", category="Account & Profile", display_order=8),
                    FAQItem(question="How do I manage my addresses?", answer="Go to Profile → Saved Addresses. You can add new addresses, edit existing ones, set a default address, or delete addresses you no longer use.", category="Account & Profile", display_order=9),
                    FAQItem(question="How do I upgrade my tier?", answer="Your tier is based on lifetime points earned: Bronze (0+), Silver (1,000+), Gold (5,000+), and Platinum (15,000+). Each tier unlocks higher point multipliers and exclusive benefits.", category="Loyalty Tiers", display_order=10),
                    FAQItem(question="What are the benefits of higher tiers?", answer="Higher tiers offer increased point multipliers (up to 3x), exclusive catalog items, birthday bonuses, priority support, and special rewards. Check your Tier Benefits screen for full details.", category="Loyalty Tiers", display_order=11),
                    FAQItem(question="How does the referral program work?", answer="Share your unique referral code with friends. When they sign up using your code, both you and your friend earn bonus points. You earn 100 pts per referral and your friend gets 50 pts.", category="Referral", display_order=12),
                    FAQItem(question="Why can't I upload a bill?", answer="Make sure your bill is a clear photo or PDF, under 10MB, and shows the invoice number, vendor name, purchase amount, and date. Supported formats: JPG, PNG, PDF.", category="Technical", display_order=13),
                    FAQItem(question="The app is not working properly. What should I do?", answer="Try closing and reopening the app. If the issue persists, clear the app cache from your phone settings. For ongoing issues, contact our support team through the Contact Us option.", category="Technical", display_order=14),
                    FAQItem(question="Is my data secure?", answer="Yes, we use industry-standard encryption to protect your personal data and transactions. We never share your information with third parties without your explicit consent.", category="Technical", display_order=15),
                ]
                for faq in faqs:
                    session.add(faq)

            await session.commit()
        except Exception as e:
            await session.rollback()
            print(f"[init_db] Warning: {e}")


async def seed_demo_data():
    """Seed comprehensive demo data for testing — user, products, offers, ledger entries."""
    from sqlalchemy import select, func as sa_func
    from datetime import datetime, timedelta, timezone

    from app.models.admin import Admin
    from app.models.product import ProductCategory, Product, Offer
    from app.models.user import User
    from app.models.points_ledger import PointsLedger
    from app.models.extra import Notification

    async with async_session_factory() as session:
        try:
            # ── Fetch seeded admin and categories ──
            admin_result = await session.execute(
                select(Admin).where(Admin.email == settings.DEFAULT_ADMIN_EMAIL).limit(1)
            )
            admin = admin_result.scalar_one_or_none()
            if not admin:
                return {"error": "No admin found. Call init-db first."}

            cat_result = await session.execute(
                select(ProductCategory).order_by(ProductCategory.display_order)
            )
            cats = {c.name: c for c in cat_result.scalars().all()}
            if not cats:
                return {"error": "No categories found. Call init-db first."}

            now = datetime.now(timezone.utc)

            # ── Helper: map category name to UUID ──
            def cat_id(name):
                if name in cats:
                    return cats[name].id
                return list(cats.values())[0].id  # fallback to first

            # ── 1. Seed Demo User ──
            # Look up by email first, then by phone as fallback
            user_result = await session.execute(
                select(User).where(User.email == "john@example.com").limit(1)
            )
            user = user_result.scalar_one_or_none()

            if not user:
                # Check by phone in case a previous run created the user with a different email
                user_phone = await session.execute(
                    select(User).where(User.phone == "+919876543210").limit(1)
                )
                user = user_phone.scalar_one_or_none()

            if not user:
                user = User(
                    full_name="John Doe",
                    email="john@example.com",
                    phone="+919876543210",
                    business_name="JD Constructions",
                    address_line1="123 Main Street",
                    address_line2="Indiranagar",
                    city="Bangalore",
                    state="Karnataka",
                    pincode="560038",
                    points_balance=1250,
                    password_hash=hash_password("Demo@123"),
                    status="ACTIVE",
                    referral_code="JOHN123",
                )
                session.add(user)
                await session.flush()
                print(f"✅ Seeded demo user: {user.full_name} (balance: {user.points_balance})")
            else:
                print(f"ℹ️  User {user.email or user.phone} exists, updating details")
                user.email = "john@example.com"
                user.full_name = "John Doe"
                user.phone = "+919876543210"
                user.business_name = "JD Constructions"
                user.address_line1 = "123 Main Street"
                user.address_line2 = "Indiranagar"
                user.city = "Bangalore"
                user.state = "Karnataka"
                user.pincode = "560038"
                user.points_balance = 1250
                user.password_hash = hash_password("Demo@123")
                user.status = "ACTIVE"
                user.referral_code = "JOHN123"

            # ── 2. Seed Products ──
            products_data = [
                ("Wireless Headphones", "Premium noise-cancelling wireless headphones with 30-hour battery life, deep bass, and comfortable over-ear design.", "🎧", "Electronics", 500, 2499, 25),
                ("Premium Coffee Mug", "Elegant ceramic coffee mug with 350ml capacity. Microwave and dishwasher safe. Minimalist design with gold accent.", "☕", "Lifestyle", 200, 399, 50),
                ("Running Shoes", "Lightweight breathable running shoes with cushioned sole. Perfect for daily jogging and workouts.", "👟", "Fashion", 800, 3999, 15),
                ("Gift Hamper", "Curated gift hamper with gourmet chocolates, premium tea, and artisanal snacks. Perfect for gifting.", "🎁", "Food", 350, 999, 30),
                ("Smart Watch", "Feature-packed smartwatch with heart rate monitor, step tracker, sleep analysis, and 7-day battery life.", "⌚", "Electronics", 1200, 5999, 10),
                ("Backpack", "Durable 30L travel backpack with laptop compartment, USB charging port, and ergonomic shoulder straps.", "🎒", "Lifestyle", 600, 1999, 20),
                ("Bluetooth Speaker", "Portable waterproof Bluetooth speaker with 360° sound, 12-hour playtime, and built-in microphone.", "🔊", "Electronics", 450, 1499, 35),
                ("Sunglasses", "UV400 protective sunglasses with polarized lenses. Stylish aviator design with lightweight metal frame.", "🕶️", "Fashion", 300, 899, 40),
            ]

            seeded_products = {}
            for name, desc, emoji, cat_name, price, mrp, stock in products_data:
                existing = await session.execute(
                    select(Product).where(Product.name == name).limit(1)
                )
                product = existing.scalar_one_or_none()
                if not product:
                    product = Product(
                        name=name,
                        description=desc,
                        emoji=emoji,
                        category_id=cat_id(cat_name),
                        points_price=price,
                        mrp=float(mrp),
                        stock=stock,
                        status="ACTIVE",
                        created_by_id=admin.id,
                    )
                    session.add(product)
                    await session.flush()
                seeded_products[name] = product

            print(f"✅ Seeded {len(products_data)} products")

            # ── 3. Seed Offers on some products ──
            offers_data = [
                ("Wireless Headphones", "Weekend Special", "POINTS_REDUCTION", 100, now - timedelta(days=1), now + timedelta(days=10)),
                ("Bluetooth Speaker", "Flash Sale", "POINTS_REDUCTION", 75, now - timedelta(days=2), now + timedelta(days=5)),
                ("Gift Hamper", "Diwali Offer", "POINTS_REDUCTION", 50, now - timedelta(days=5), now + timedelta(days=25)),
                ("Smart Watch", "Premium Deal", "POINTS_REDUCTION", 200, now - timedelta(days=1), now + timedelta(days=15)),
            ]

            for prod_name, offer_name, disc_type, disc_val, start_dt, end_dt in offers_data:
                product = seeded_products.get(prod_name)
                if not product:
                    continue
                existing = await session.execute(
                    select(Offer).where(
                        Offer.product_id == product.id,
                        Offer.offer_name == offer_name,
                    ).limit(1)
                )
                if not existing.scalar_one_or_none():
                    offer = Offer(
                        product_id=product.id,
                        offer_name=offer_name,
                        discount_type=disc_type,
                        discount_value=disc_val,
                        original_price=product.points_price,
                        start_datetime=start_dt,
                        end_datetime=end_dt,
                        status="ACTIVE",
                        created_by_id=admin.id,
                    )
                    session.add(offer)

            print(f"✅ Seeded {len(offers_data)} active offers")                # ── 4. Seed Points Ledger Entries (for wallet & streak) ──
            # Note: Redemption debit entries are created in step 5 alongside the Redemption records
            today = now.date()
            ledger_entries = [
                # (days_ago, points, type, reason) — days_ago=0 means today
                (0, 250, "CREDIT", "Purchase at Store A"),
                (1, 100, "CREDIT", "Referral Bonus — Sarah joined"),
                (2, 50, "CREDIT", "Daily Streak Bonus"),
                (3, 180, "CREDIT", "Purchase at Electronics Hub"),
                (4, 200, "CREDIT", "Sign-up Welcome Bonus"),
                (5, 320, "CREDIT", "Purchase at Electronics Hub"),
                (8, 200, "CREDIT", "Birthday Bonus"),
                (14, 50, "DEBIT", "Points Expired — Q1 Bonus"),
            ]

            existing_ledger = await session.execute(
                select(sa_func.count(PointsLedger.id)).where(PointsLedger.user_id == user.id)
            )
            if existing_ledger.scalar() == 0:
                for days_ago, pts, ltype, reason in ledger_entries:
                    entry_date = today - timedelta(days=days_ago)
                    created_at = datetime.combine(entry_date, datetime.min.time(), tzinfo=timezone.utc)
                    entry = PointsLedger(
                        user_id=user.id,
                        points=pts,
                        type=ltype,
                        reason=reason,
                        created_at=created_at,
                        updated_at=created_at,
                    )
                    # For expired points — set expiry in the past
                    if "Expired" in reason:
                        entry.expiry_date = today - timedelta(days=30)
                        entry.is_expired = True
                    elif "Birthday" in reason:
                        entry.expiry_date = today + timedelta(days=150)
                    else:
                        entry.expiry_date = today + timedelta(days=180)
                    session.add(entry)
                print(f"✅ Seeded {len(ledger_entries)} points ledger entries")
            else:
                print(f"ℹ️  Ledger entries already exist for user")

            # ── 5. Seed Redemption Orders (so My Orders API returns data) ──
            from app.models.redemption import Redemption

            delivery_addr = {
                "name": "John Doe",
                "street": "123 Main Street",
                "area": "Indiranagar",
                "city": "Bangalore",
                "state": "Karnataka",
                "pincode": "560038",
                "phone": "+91 98765 43210",
            }

            redemptions_data = [
                # (product_name, quantity, points_used, status, tracking, courier, days_ago, est_delivery_days)
                ("Wireless Headphones", 1, 500, "DELIVERED", "TRK20260618001", "Delhivery", 2, 2),
                ("Premium Coffee Mug", 1, 200, "DELIVERED", "TRK20260616002", "Blue Dart", 4, 2),
                ("Smart Watch", 1, 1200, "OUT_FOR_DELIVERY", "TRK20260617003", "Delhivery", 3, 4),
                ("Running Shoes", 1, 800, "PROCESSING", None, None, 1, 4),
                ("Backpack", 1, 600, "DELIVERED", "TRK20260614005", "Ecom Express", 6, 2),
            ]

            existing_redemptions = await session.execute(
                select(sa_func.count(Redemption.id)).where(Redemption.user_id == user.id)
            )
            if existing_redemptions.scalar() == 0:
                for prod_name, qty, pts, status, tracking, courier, days_ago, est_days in redemptions_data:
                    product = seeded_products.get(prod_name)
                    if not product:
                        continue
                    created_at = datetime.combine(today - timedelta(days=days_ago), datetime.min.time(), tzinfo=timezone.utc)
                    estimated = (today - timedelta(days=days_ago) + timedelta(days=est_days)).isoformat()
                    redemption = Redemption(
                        user_id=user.id,
                        product_id=product.id,
                        quantity=qty,
                        points_used=pts,
                        status=status,
                        tracking_number=tracking,
                        courier_name=courier,
                        delivery_address=delivery_addr,
                        estimated_delivery=estimated,
                        created_at=created_at,
                        updated_at=created_at,
                    )
                    session.add(redemption)
                    await session.flush()

                    # Also add a ledger entry for the redemption debit
                    ledger_entry = PointsLedger(
                        user_id=user.id,
                        redemption_id=redemption.id,
                        points=pts,
                        type="DEBIT",
                        reason=f"Redeemed: {product.name}",
                        created_at=created_at,
                        updated_at=created_at,
                        expiry_date=today + timedelta(days=180),
                    )
                    session.add(ledger_entry)

                print(f"✅ Seeded {len(redemptions_data)} redemption orders")
            else:
                print(f"ℹ️  Redemptions already exist for user")

            # ── 6. Seed Notifications ──
            notifications_data = [
                ("Points Earned 🎉", "You earned 250 pts from your purchase at Store A!", "points_earned", 0),
                ("Order Shipped 📦", "Your Smart Watch has shipped! Tracking: TRK20260617003", "order_update", 1),
                ("Points Expiring Soon ⏰", "100 pts expiring in 3 days! Redeem before they are gone.", "points_expiring", 2),
                ("Weekend Double Points 🔥", "Earn 2x points on all purchases this weekend!", "special_offer", 3),
                ("Referral Bonus 👥", "Your friend Sarah joined using your code! You earned 100 referral points.", "referral", 4),
                ("Order Delivered ✅", "Your Wireless Headphones has been delivered. Enjoy your reward!", "order_update", 5),
            ]

            existing_notifs = await session.execute(
                select(sa_func.count(Notification.id)).where(
                    Notification.recipient_id == user.id
                )
            )
            if existing_notifs.scalar() == 0:
                for title, body, ntype, days_ago in notifications_data:
                    notif_date = datetime.combine(today - timedelta(days=days_ago), datetime.min.time(), tzinfo=timezone.utc)
                    notif = Notification(
                        recipient_id=user.id,
                        title=title,
                        body=body,
                        type=ntype,
                        is_read=(days_ago > 3),
                        sent_at=notif_date,
                    )
                    session.add(notif)
                print(f"✅ Seeded {len(notifications_data)} notifications")
            else:
                print(f"ℹ️  Notifications already exist for user")

            await session.commit()
            return {
                "message": "Demo data seeded successfully",
                "user": user.full_name,
                "products": len(products_data),
                "offers": len(offers_data),
                "redemptions": len(redemptions_data),
                "ledger_entries": len(ledger_entries),
                "notifications": len(notifications_data),
            }

        except Exception as e:
            await session.rollback()
            print(f"[seed_demo_data] Error: {e}")
            import traceback as tb_mod
            tb_mod.print_exc()
            return {"error": str(e)}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: optional DB bootstrap, cleanup on shutdown."""
    setup_logging(debug=settings.DEBUG)

    if settings.RUN_STARTUP_DB_INIT:
        try:
            await asyncio.wait_for(
                init_db(),
                timeout=settings.DB_INIT_TIMEOUT_SECONDS,
            )
            logger.info("Database initialization completed")
        except Exception:
            logger.exception(
                "Database initialization failed; API will start without seeding"
            )
    else:
        logger.info("Startup DB initialization disabled (RUN_STARTUP_DB_INIT=false)")

    # Log Cloudinary status
    from app.utils.storage import _is_cloudinary_configured
    if _is_cloudinary_configured():
        print(f"☁️  Cloudinary configured — images will upload to cloud")
    else:
        print(f"⚠️  Cloudinary NOT configured — image uploads will fail on Vercel!")
        print(f"   Set CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET")

    print(f"✅ {settings.APP_NAME} backend is ready!")
    print(f"📝 API Docs: http://localhost:8000/docs")
    print(f"🔑 Default Admin: {settings.DEFAULT_ADMIN_EMAIL} (set DEFAULT_ADMIN_PASSWORD in env)")

    if len(settings.SECRET_KEY) < 32 or settings.SECRET_KEY.startswith("change-"):
        logger.warning("SECRET_KEY is missing or using an insecure default value")
    if settings.DEFAULT_ADMIN_PASSWORD in {"", "Admin@123456"}:
        logger.warning("DEFAULT_ADMIN_PASSWORD is using the public default value")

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
# CORS — allow origins from settings
# Note: When allow_origins=["*"], we cannot use allow_credentials=True
# (CORS spec violation). JWT is sent via Authorization header, not cookies,
# so credentials are not needed.
origins = [origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()]
if "*" in origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["*"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["*"],
    )


# Global exception handler — catches unhandled 500 errors and returns JSON instead of plain 500
# IMPORTANT: Always includes CORS headers because the CORSMiddleware might not
# add them to error responses, causing the browser to block them with a CORS error.
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catch unhandled exceptions and return proper JSON with CORS headers.
    Let FastAPI's built-in handler deal with HTTPExceptions so proper
    status codes (401, 404, 409, etc.) are preserved."""
    if isinstance(exc, FastAPIHTTPException):
        raise exc
    error_msg = str(exc) if str(exc) else "An unexpected error occurred"
    tb = traceback.format_exc()
    logger.error("[UNHANDLED ERROR] %s\n%s", error_msg, tb)
    if settings.DEBUG:
        content = {"detail": error_msg, "error_type": type(exc).__name__}
    else:
        content = {"detail": "An unexpected error occurred"}
    # Add CORS headers manually — CORSMiddleware doesn't always add them to 500 responses
    # Per CORS spec, Access-Control-Allow-Credentials: true cannot be used with origin *
    origin = request.headers.get("origin", "")
    cors_origin = origin if origin else "*"
    cors_creds = "false" if cors_origin == "*" else "true"
    return JSONResponse(
        status_code=500,
        content=content,
        headers={
            "Access-Control-Allow-Origin": cors_origin,
            "Access-Control-Allow-Credentials": cors_creds,
        },
    )


# Global rate limiter middleware
@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    """Apply rate limiting to API and maintenance routes."""
    if request.method == "OPTIONS":
        return await call_next(request)
    path = request.url.path
    if path.startswith(("/api/", "/admin")):
        # Auth routes have their own stricter rate limiting
        if path.startswith("/api/auth/"):
            response = await call_next(request)
            return response
        client_ip = get_client_ip(request)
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


@app.get("/ready")
async def readiness_check():
    """Readiness probe that verifies the database is reachable.

    Results are cached briefly and coalesced so repeated probes cannot exhaust
    the per-instance connection pool.
    """
    global _ready_checked_at, _ready_ok

    now = time.monotonic()
    if _ready_checked_at and now - _ready_checked_at < _READY_CACHE_SECONDS:
        if _ready_ok:
            return {"status": "ready", "database": "reachable"}
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "database": "unreachable"},
        )

    async with _ready_lock:
        now = time.monotonic()
        if _ready_checked_at and now - _ready_checked_at < _READY_CACHE_SECONDS:
            if _ready_ok:
                return {"status": "ready", "database": "reachable"}
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "database": "unreachable"},
            )

        async def _ping() -> None:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))

        try:
            await asyncio.wait_for(_ping(), timeout=5)
            _ready_ok = True
        except Exception as exc:
            logger.warning("Readiness check failed: %s", type(exc).__name__)
            _ready_ok = False

        _ready_checked_at = time.monotonic()

    if _ready_ok:
        return {"status": "ready", "database": "reachable"}
    return JSONResponse(
        status_code=503,
        content={"status": "not_ready", "database": "unreachable"},
    )


@app.post("/admin/seed-demo")
async def manual_seed_demo(_current_user=Depends(require_super_admin)):
    """Seed comprehensive demo data: user, products, offers, ledger entries, notifications."""
    try:
        result = await seed_demo_data()
        if "error" in result:
            logger.error("Demo seeding failed: %s", result["error"])
            return JSONResponse(
                status_code=400,
                content={"detail": "Demo seeding failed"},
            )
        return result
    except Exception:
        logger.exception("Demo seeding failed")
        return JSONResponse(
            status_code=500,
            content={"detail": "Demo seeding failed"},
        )


@app.post("/admin/init-db")
async def manual_init_db(_current_user=Depends(require_super_admin)):
    """Manually trigger database initialization (create tables + seed data)."""
    try:
        await init_db()
        return {"message": "Database initialized successfully"}
    except Exception:
        logger.exception("Database initialization failed")
        return JSONResponse(
            status_code=500,
            content={"detail": "Database initialization failed"},
        )
