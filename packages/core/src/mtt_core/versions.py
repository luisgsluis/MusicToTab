"""Retención explícita de versiones históricas.

La ejecución normal nunca llama a este helper: `ScoreVersion` es inmutable y las revisiones se
conservan. Solo una política de retención administrativa, con backup y ventana documentada, puede
podar versiones de forma deliberada.
"""

import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mtt_core.models import Export, MusicalEventRow, ScoreVersion


async def keep_only_version(
    session: AsyncSession, track_id: uuid.UUID, keep_id: uuid.UUID
) -> list[str]:
    """Operación destructiva de retención: deja `keep_id` como única versión de la pista.

    Borra las demás (con sus eventos y
    exportaciones) y desconecta el historial (`parent_id = NULL`). Devuelve los URIs de las
    exportaciones borradas para que el llamante los elimine del almacenamiento (best-effort).
    No hace commit."""
    old_ids = list(
        (
            await session.scalars(
                select(ScoreVersion.id).where(
                    ScoreVersion.track_id == track_id,
                    ScoreVersion.id != keep_id,
                )
            )
        ).all()
    )
    # rompe la auto-referencia parent_id antes de borrar (FK en Postgres) y deja la versión
    # conservada sin padre: ya no hay historial que recorrer.
    await session.execute(
        update(ScoreVersion).where(ScoreVersion.track_id == track_id).values(parent_id=None)
    )
    if not old_ids:
        return []
    await session.execute(
        delete(MusicalEventRow).where(MusicalEventRow.score_version_id.in_(old_ids))
    )
    exports = list(
        (await session.scalars(select(Export).where(Export.score_version_id.in_(old_ids)))).all()
    )
    uris = [e.uri for e in exports]
    for e in exports:
        await session.delete(e)
    await session.execute(delete(ScoreVersion).where(ScoreVersion.id.in_(old_ids)))
    return uris
