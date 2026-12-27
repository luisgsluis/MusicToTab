## Objetivo

- Tarea(s): <!-- IM-xxx / F-x -->
- Problema y resultado esperado:

## Criterios de aceptación

- [ ] Los criterios son observables y están demostrados con evidencia.
- [ ] El perfil/comportamiento solicitado coincide con el efectivo o el downgrade es explícito.
- [ ] Se han considerado estados de error, vacío, reintento y cancelación aplicables.

## Verificación

- [ ] `uv run ruff check .`
- [ ] `uv run mypy apps/api/src packages/core/src packages/model-adapters/src packages/notation-engine/src packages/music-schema/src packages/observability/src services/orchestrator/src`
- [ ] `uv run pytest`
- [ ] `npm run lint` en `apps/web`
- [ ] `npm run build` en `apps/web`
- Evidencia adicional / benchmark / capturas:

## Seguridad, datos y operación

- [ ] No hay tokens, secretos ni datos personales en URL, logs o artefactos.
- [ ] Autorización, migración, retención y rollback están cubiertos o no aplican (explicar).
- [ ] Logs/métricas identifican versión efectiva y fallo sin exponer secretos.

## Despliegue y rollback

- Pasos de despliegue:
- Pasos de rollback:
- Riesgos conocidos:

## Definition of Done

- [ ] He revisado [`docs/DEFINITION_OF_DONE.md`](../docs/DEFINITION_OF_DONE.md).
- [ ] He actualizado `PLAN.md`, ADR/model card/runbook y el informe de avance cuando aplica.
