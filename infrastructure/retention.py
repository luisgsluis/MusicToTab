"""Ejecuta la política de retención de derivados (T5). Programar por cron/tarea.

    uv run python infrastructure/retention.py
"""

import asyncio

from mtt_core.config import get_settings
from mtt_core.db import create_engine, create_sessionmaker
from mtt_core.retention import apply_retention
from mtt_core.storage import build_storage


async def main() -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    sessionmaker = create_sessionmaker(engine)
    storage = build_storage(settings)
    if settings.retention_derived_days <= 0:
        print("Retención desactivada (MTT_RETENTION_DERIVED_DAYS=0). Nada que hacer.")
    else:
        removed = await apply_retention(sessionmaker, storage, settings)
        print(
            f"Retención aplicada (> {settings.retention_derived_days} días): "
            f"{removed['assets']} assets y {removed['exports']} exportaciones borrados."
        )
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
