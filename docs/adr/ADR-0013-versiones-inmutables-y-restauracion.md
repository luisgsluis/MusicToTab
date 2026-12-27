# ADR-0013: Versiones inmutables y restauración

- **Estado:** Aceptada
- **Fecha:** 2026-08-23
- **Tareas:** IM-201…203

## Contexto

La revisión v1.9 cambió el producto a “una sola versión por pista”: la edición borraba eventos en
el sitio y el posproceso eliminaba revisiones y exportaciones previas. Esto contradecía el contrato
de `ScoreVersion`, hacía imposible recuperar trabajo y convertía autosave en pérdida inmediata.

## Decisión

- `ScoreVersion` es un snapshot inmutable de eventos. Edición, re-transcripción y regeneración
  crean una revisión nueva con `parent_id`; nunca modifican ni podan la base.
- Las exportaciones permanecen vinculadas al snapshot que las originó.
- El control optimista compara `base_revision` con la revisión máxima de la pista.
- El editor puede abrir cualquier revisión en modo lectura. Restaurar una histórica crea una nueva
  revisión hija de la última, copiando el contenido histórico; no mueve punteros ni reescribe datos.
- La retención destructiva queda fuera del flujo normal y requiere una política administrativa con
  backup/rollback explícitos.
- Se usan snapshots completos por simplicidad y seguridad. Los deltas quedan como optimización
  futura solo si benchmarks de almacenamiento lo justifican.

## Consecuencias

El almacenamiento crece con las revisiones, pero edición, rollback, auditoría, comparación y E2E
son deterministas. La UI puede comparar revisiones sin depender de datos ya eliminados.

## Rollback

No se vuelve a sobrescritura destructiva. Ante presión de almacenamiento se añade compactación o
retención explícita después de backup probado, preservando al menos las revisiones marcadas.
