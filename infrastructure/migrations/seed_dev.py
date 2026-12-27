"""Seed de desarrollo: crea el usuario dev@example.com / devpassword si no existe.

Uso: uv run python infrastructure/migrations/seed_dev.py
"""

import asyncio

from api.config import get_settings
from api.db import create_engine, create_sessionmaker
from api.models import User
from api.security import hash_password
from sqlalchemy import select

DEV_EMAIL = "dev@example.com"
DEV_PASSWORD = "devpassword"  # noqa: S105 — credencial solo de desarrollo local


async def main() -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session:
        existing = await session.scalar(select(User).where(User.email == DEV_EMAIL))
        if existing is not None:
            print(f"El usuario {DEV_EMAIL} ya existe; nada que hacer.")
        else:
            session.add(User(email=DEV_EMAIL, password_hash=hash_password(DEV_PASSWORD)))
            await session.commit()
            print(f"Usuario de desarrollo creado: {DEV_EMAIL} / {DEV_PASSWORD}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
