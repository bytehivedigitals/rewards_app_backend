"""Standalone database initializer.

Run this to create tables and seed default data:
    python init_db.py
"""

import asyncio
from app.main import init_db


async def main():
    print("🚀 Initializing database...")
    await init_db()
    print("✅ Database initialized successfully!")


if __name__ == "__main__":
    asyncio.run(main())
