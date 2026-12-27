# Definition of Done

Esta definición se aplica a cambios de producto, modelos, datos, infraestructura y documentación.
Una tarea solo puede marcarse como completada cuando los puntos aplicables están demostrados en la
PR; si alguno no aplica, debe indicarse el motivo.

## Producto y aceptación

- Los criterios de aceptación son observables y están enlazados con la tarea `IM-*` o `F*`.
- El comportamiento solicitado y el comportamiento efectivo coinciden, incluidos fallback,
  errores y estados vacíos.
- Los cambios de contrato/API, esquema o UX incluyen compatibilidad o una migración explícita.

## Calidad y pruebas

- Ruff, mypy, pytest, ESLint y Next build están en verde.
- Hay pruebas unitarias y/o de integración para el camino feliz y los fallos relevantes.
- Los cambios de modelos se evalúan con el corpus versionado y no se aceptan solo por inspección.
- No se reduce cobertura funcional eliminando o relajando pruebas sin una justificación aprobada.

## Datos, seguridad y privacidad

- No se exponen tokens, secretos, audio ni datos personales en URL, logs o artefactos públicos.
- Se revisan autorización por propietario, expiración, retención y cifrado cuando apliquen.
- Las migraciones preservan datos, tienen comprobación previa y estrategia de rollback.

## Operación y observabilidad

- Logs y métricas permiten identificar versión efectiva, etapa, error y `trace_id` sin secretos.
- Se documentan impacto de capacidad, recursos, latencia y coste para cambios de ML/worker.
- El despliegue y el rollback son reproducibles; no dependen del entorno personal del autor.

## Documentación y recuperación

- `PLAN.md`, ADR, model card, runbook y documentación de usuario se actualizan cuando corresponda.
- La PR explica cómo verificar el cambio y cómo volver al estado anterior.
- El avance se registra en `docs/AVANCE_PLAN_MEJORA.md` con evidencia concreta.
