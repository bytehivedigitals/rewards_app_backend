"""Create or update the SmartKlub admin using the live database config.

Run from the backend directory so backend/.env is loaded:
    python create_admin_smartklub.py
"""
import asyncio
import uuid

from sqlalchemy import select

from app.config import settings
from app.core.security import hash_password
from app.db.session import async_session_factory
from app.models.admin import Admin

ADMIN_EMAIL = "smartklub@gmail.com"
ADMIN_PASSWORD = "Admin@12345"
ADMIN_NAME = "SmartKlub Admin"
ADMIN_ROLE = "SUPER_ADMIN"


async def main() -> None:
    password_hash = hash_password(ADMIN_PASSWORD)

    async with async_session_factory() as session:
        result = await session.execute(
            select(Admin).where(Admin.email == ADMIN_EMAIL).limit(1)
        )
        admin = result.scalars().first()

        if admin:
            admin.password_hash = password_hash
            admin.role = ADMIN_ROLE
            admin.status = "ACTIVE"
            action = "updated"
        else:
            admin = Admin(
                id=uuid.uuid4(),
                name=ADMIN_NAME,
                email=ADMIN_EMAIL,
                password_hash=password_hash,
                role=ADMIN_ROLE,
                status="ACTIVE",
            )
            session.add(admin)
            action = "created"

        await session.commit()
        await session.refresh(admin)

    print(f"OK admin {action}: {admin.email} | role={admin.role} | status={admin.status}")


if __name__ == "__main__":
    asyncio.run(main())
    print(f"Database: {settings.DATABASE_URL.split('@')[1]}")