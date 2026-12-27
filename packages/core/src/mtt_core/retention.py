"""Retención y caducidad de artefactos derivados (§13.2, T5).

Stems, previews y exportaciones pueden caducar antes que el audio original para reducir coste y
exposición. Esta rutina borra de la base de datos y del almacén los derivados más antiguos que la
ventana configurada. Pensada para ejecutarse periódicamente (cron / tarea programada):

    uv run python infrastructure/retention.py

En almacenamiento S3/MinIO puede combinarse con reglas de lifecycle del bucket sobre los prefijos
`.../stems/`, `.../preview.*` y `.../exports/` para el borrado físico diferido.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from mtt_core.config import Settings
from mtt_core.models import AudioAsset, Export
from mtt_core.storage import Storage

DERIVED_KINDS = ("stem", "preview", "normalized", "waveform")


async def apply_retention(
    sessionmaker: async_sessionmaker,
    storage: Storage,
    settings: Settings,
    now: datetime | None = None,
) -> dict[str, int]:
    """Borra derivados y exportaciones más antiguos que la ventana. Devuelve el recuento."""
    now = now or datetime.now(UTC)
    removed = {"assets": 0, "exports": 0}
    if settings.retention_derived_days <= 0:
        return removed
    cutoff = now - timedelta(days=settings.retention_derived_days)

    async with sessionmaker() as session:
        assets = (
            await session.scalars(
                select(AudioAsset).where(
                    AudioAsset.kind.in_(DERIVED_KINDS),
                    AudioAsset.status == "ready",
                    AudioAsset.created_at < cutoff,
                )
            )
        ).all()
        for a in assets:
            if (a.meta or {}).get("shared_demo_asset"):
                # La fila pertenece a una copia privada, pero el objeto físico a la plantilla.
                # La demo debe seguir completa durante toda la vida de la cuenta.
                continue
            try:
                await storage.delete_object(a.uri)
            except Exception:  # noqa: BLE001 — el objeto puede no existir
                pass
            await session.delete(a)
            removed["assets"] += 1

        exports = (
            await session.scalars(select(Export).where(Export.created_at < cutoff))
        ).all()
        for e in exports:
            try:
                await storage.delete_object(e.uri)
            except Exception:  # noqa: BLE001
                pass
            await session.delete(e)
            removed["exports"] += 1

        await session.commit()
    return removed
